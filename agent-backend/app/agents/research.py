"""Typed hand-off between Pi's research and the platform."""

import ipaddress
import os
import re
import socket
import time
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Literal
from urllib.parse import urljoin, urlsplit

import feedparser
import httpx
from bs4 import BeautifulSoup
from pydantic import AwareDatetime, BaseModel, Field, HttpUrl, TypeAdapter

from app.domain.media import MAX_BYTES
from app.domain.prices import Money
from app.storage.db import Text

from . import pi


class Offer(BaseModel):
    merchant: Text
    url: str
    amount: Money
    currency: str = Field(pattern="^[A-Z]{3}$")
    unit: Text
    evidence: str = Field(
        min_length=1,
        max_length=2000,
        coerce_numbers_to_str=True,
        description="Only the exact displayed price token, e.g. €1.234,50. Other details go in market_evidence.",
    )
    market_evidence: str | None = None
    source_quoted_at: date | None = None
    availability: str | None = None
    condition: str | None = None
    tax_shipping: str | None = None


class MarketSample(Offer):
    basis: Text = Field(description="原页的参考口径和限制，例如起订量、历史日期、售罄或指导价区间。")
    amount_max: Money | None = None
    evidence_max: str | None = None


class Candidate(BaseModel):
    url: str
    reason: str


class PricingReport(BaseModel):
    status: Literal["quoted", "missing", "unavailable"]
    reason: str
    candidates: list[Candidate] = Field(default_factory=list)
    quote: Offer | None = None
    sample: MarketSample | None = Field(
        default=None, description="独立的公开参考样本。单件实价缺失时仍可提供，不当作单件在售报价。"
    )


class Dispatch(BaseModel):
    title: Text
    source_name: Text = Field(description="该 URL 的实际发布机构名称。区分当事方、新闻媒体与转载者。")
    source_role: str | None = Field(
        default=None, description="说明发布者与这条消息的关系，以及该来源怎样满足任务指令。"
    )
    url: str
    # Drafts carry the publisher's original notation. The editor resolves precision
    # and timezone before the article reaches the API or the database.
    published_at: str | None = Field(None, description="来源标注的发布时间和原时区")
    published_on: str | None = Field(None, description="来源仅标注日期时填写")
    publication_note: str | None = Field(None, description="原文时间依据及原时区，冲突时说明选择理由")
    repair_index: int | None = Field(None, description="仅补查时填入被更正候选的 index")
    category_id: str | None = None
    tags: list[str] = []
    summary: str = Field(min_length=1)
    body: str = Field(min_length=1)
    evidence: str = Field(
        min_length=1,
        max_length=2000,
        description="A short verbatim phrase copied from this URL in its original language.",
    )
    image_urls: list[str] = []
    theme: str | None = None
    alt: str = "资讯配图"
    publish: bool = Field(
        description="根据任务要求决定是否可展示。未满足指定来源要求的线索不列入 items。"
    )


class Pair(BaseModel):
    base: str = Field(pattern="^[A-Z]{3}$")
    quote: str = Field(pattern="^[A-Z]{3}$")
    units: Decimal = Field(gt=0, default=Decimal(1))
    value: Decimal = Field(gt=0)


class Fixing(BaseModel):
    status: Literal["quoted", "missing", "unavailable"]
    reason: str
    url: str | None = None
    source_day: date | None = None
    published_at: AwareDatetime | None = None
    rates: list[Pair] = []


class SourcedDispatch(Dispatch):
    evidence: str | None
    source_note: str | None = None


class Resolution(BaseModel):
    url: Text
    reason: Text


class Bulletin(BaseModel):
    items: list[Dispatch]
    resolved: list[Resolution] = Field(
        default_factory=list,
        description="上轮待查线索已排除或改用其他官方原文时，给出原 URL 及处理依据",
    )
    reason: str = ""
    more: bool = False
    status: Literal["ok", "unavailable"] = "ok"


class SourcedBulletin(BaseModel):
    items: list[SourcedDispatch]
    reason: str = ""
    omitted: list[dict] = []
    discovered: int = 0
    recovered: int = 0
    unresolved: list[dict] = []
    more: bool = False
    repair_error: str | None = None
    excluded: list[dict] = []
    resolved: list[Resolution] = []
    continuation: str = ""


def bind_news(payload, response, context):
    """Retain article URLs read by the agent. Never label a paraphrase as a quotation."""
    result = SourcedBulletin(items=[], reason=payload.get("reason") or "")
    if not isinstance(payload.get("items"), list):
        raise pi.ResearchError("invalid_research_fields", response.calls)
    pending = {r["url"] for r in context.get("unresolved", []) if isinstance(r.get("url"), str)}
    if isinstance(payload.get("resolved"), list):
        for row in payload["resolved"]:
            try:
                resolved = Resolution.model_validate(row)
            except ValueError:
                continue
            if resolved.url in pending:
                result.resolved.append(resolved)
    result.discovered = len(payload["items"])
    result.more = bool(payload.get("more") or response.interrupted)
    for index, entry in enumerate(payload["items"]):
        try:
            item = Dispatch.model_validate(entry)
            TypeAdapter(HttpUrl).validate_python(item.url)
            if context.get("kind") == "rss" and item.url not in context["feed"]:
                raise pi.ResearchError("outside_feed", response.calls)
            if not response.pages.get(item.url):
                response.verify(item.url, item.evidence)
            saved = SourcedDispatch.model_validate(item.model_dump())
            if not response.contains(item.url, item.evidence):
                saved.source_note, saved.evidence = item.evidence, None
            result.items.append(saved)
        except (ValueError, pi.ResearchError) as exc:
            details = {
                "index": index,
                "reason": str(exc) if isinstance(exc, pi.ResearchError) else "invalid_research_fields",
            }
            if hasattr(exc, "errors"):
                details["fields"] = [
                    {"field": ".".join(map(str, err["loc"])), "error": err["type"]}
                    for err in exc.errors(include_input=False, include_context=False, include_url=False)
                ]
            result.omitted.append(details)
            row = entry if isinstance(entry, dict) else {}
            result.unresolved.append({**details, "url": row.get("url"), "title": row.get("title")})
    return result


class RegionalPrice(PricingReport):
    region_id: str


class PriceBatch(BaseModel):
    sku: str
    regions: list[RegionalPrice]


def unavailable(raw):
    if any(c.get("error_code") == "search_rate_limited" for c in raw.calls):
        return pi.ResearchError("search_rate_limited", raw.calls)
    return pi.ResearchError("research_unavailable", raw.calls)


def price_token(item, raw):
    # Match only the amount already submitted by Pi. Never extract or rank prices.
    if raw.contains(item.url, item.evidence):
        return item.evidence
    candidates = [format(item.amount, ",.2f"), format(item.amount, ".2f")]
    if item.amount == item.amount.to_integral_value():
        candidates.extend([format(item.amount, ",.0f"), format(item.amount, ".0f")])
    for token in candidates:
        for value in (token, token.translate(str.maketrans(".,", ",."))):
            pattern = r"(?<!\d)(?<!\d[.,])" + re.escape(value) + r"(?![.,]?\d)"
            if re.search(pattern, item.evidence) and re.search(pattern, raw.pages.get(item.url, "")):
                return value
    raw.verify(item.url, item.evidence)


def verified_sample(sample, raw):
    if not sample:
        return None
    try:
        item = MarketSample.model_validate(sample)
        TypeAdapter(HttpUrl).validate_python(item.url)
        if item.amount <= 0:
            return None
        item.evidence = price_token(item, raw)
        if item.amount_max is not None:
            if item.amount_max < item.amount or not item.evidence_max:
                return None
            upper = item.model_copy(update={"amount": item.amount_max, "evidence": item.evidence_max})
            item.evidence_max = price_token(upper, raw)
        return item
    except (ValueError, pi.ResearchError):
        # A broken secondary citation must never suppress a verified primary offer.
        return None


def price_result(payload, raw, region_id):
    """Bind the model's choice to this task and to an actual product page."""
    if not isinstance(payload, dict) or payload.get("region_id", region_id) != region_id:
        raise pi.ResearchError("invalid_region_response", raw.calls)
    # Optional notes are independent of the selected quote.
    notes = payload.get("candidates")
    report = PricingReport.model_validate(
        {
            **payload,
            "candidates": [],
            "sample": verified_sample(payload.get("sample"), raw),
            "quote": payload.get("quote") if payload.get("status") == "quoted" else None,
        }
    )
    if report.status == "unavailable":
        raise unavailable(raw)
    if report.status == "quoted":
        item = report.quote
        if not item or item.amount <= 0:
            raise pi.ResearchError("missing_quote", raw.calls)
        TypeAdapter(HttpUrl).validate_python(item.url)
        token = price_token(item, raw)
        if token != item.evidence:
            item.market_evidence = "\n".join(filter(None, [item.market_evidence, item.evidence]))
            item.evidence = token
    else:
        if not raw.pages and (not raw.calls or any(c["error"] for c in raw.calls)):
            raise unavailable(raw)
        report.quote = None
    for candidate in notes if isinstance(notes, list) else []:
        if (
            isinstance(candidate, dict)
            and isinstance(candidate.get("url"), str)
            and candidate["url"] in raw.pages
            and isinstance(candidate.get("reason"), str)
        ):
            report.candidates.append(Candidate.model_validate(candidate))
    return report


def price_batch(contexts):
    """One autonomous Pi turn for one SKU. Keep valid regions when another is incomplete."""
    context = {
        "product": contexts[0]["product"],
        "task_instruction": contexts[0].get("task_instruction"),
        "convertible_currencies": contexts[0].get("convertible_currencies", []),
        "regions": [
            {
                k: v
                for k, v in c.items()
                if k not in ("product", "convertible_currencies", "task_instruction")
            }
            for c in contexts
        ],
    }
    return research("gpu-reference-price", context)


def regional_results(raw, context):
    rows = raw.payload.get("regions")
    if raw.payload.get("sku") != context["product"]["sku"] or not isinstance(rows, list):
        raise pi.ResearchError("invalid_batch_response", raw.calls)
    results = {}
    for region in context["regions"]:
        key = region["region_id"]
        matches = [r for r in rows if isinstance(r, dict) and r.get("region_id") == key]
        if len(matches) != 1:
            results[key] = pi.ResearchError("invalid_region_response", raw.calls)
            continue
        try:
            results[key] = price_result(matches[0], raw, key)
        except ValueError:
            results[key] = pi.ResearchError("invalid_research_fields", raw.calls)
        except pi.ResearchError as exc:
            results[key] = exc
    return results, raw


def infer(skill, context, feed_items=None, remaining=None):
    response = pi.run(skill, context) if remaining is None else pi.run(skill, context, remaining)
    pages = response.pages
    if feed_items:
        for url, entry in feed_items.items():
            response.record(url, entry["text"])
    if not pages and not any(
        c["tool"] in ("web_search", "source_check") and not c["error"] for c in response.calls
    ):
        raise unavailable(response)
    try:
        if skill == "gpu-reference-price":
            if "regions" in context:
                return regional_results(response, context)
            if response.payload.get("sku") not in (None, context.get("product", {}).get("sku")):
                raise pi.ResearchError("invalid_product_response", response.calls)
            report = price_result(response.payload, response, context.get("region_id"))
        elif skill == "fx-rate":
            report = Fixing.model_validate(response.payload)
            if report.status == "unavailable":
                raise unavailable(response)
            if report.status == "quoted":
                TypeAdapter(HttpUrl).validate_python(report.url)
                if str(report.source_day) != str(context["day"]):
                    raise pi.ResearchError("source_day_mismatch", response.calls)
                for pair in report.rates:
                    response.verify(report.url, format(pair.value, "f"))
                if not any({pair.base, pair.quote} == {"USD", "CNY"} for pair in report.rates):
                    raise pi.ResearchError("missing_usd_cny", response.calls)
        else:
            if response.payload.get("status") == "unavailable":
                if not response.payload.get("items"):
                    raise unavailable(response)
                response.interrupted = True
            report = bind_news(response.payload, response, context)
        return report, response
    except ValueError as exc:
        error = pi.ResearchError("invalid_research_fields", response.calls)
        if hasattr(exc, "errors"):
            error.fields = exc.errors(include_input=False, include_context=False, include_url=False)
        raise error from exc


def repair_news(report, raw, context, feed_items, remaining):
    """Only Pi can substitute a different source. Never discard a valid sibling."""
    if (
        not report.unresolved
        or raw.interrupted
        or remaining < 1
        or os.getenv("PI_CORRECTIONS", "1") == "0"
    ):
        return
    feedback = {
        "issues": report.unresolved,
        "read_urls": list(raw.pages),
        "instruction": (
            "只补查 issues 中的候选，已收到的其他资讯无需重发。"
            "用 fetch_content 重读原文，按实际读取成功的 URL 引用。"
            "原页不可用时可查官方同稿，核实为同一事件后在 repair_index 指明原 index。"
            "无法核实则保留空缺并说明。只用 submit_result 提交本次修正。"
        ),
    }
    try:
        fixes, receipt = infer(
            "industry-news", {**context, "correction": feedback}, feed_items, remaining
        )
    except pi.ResearchError as exc:
        raw.calls = [*raw.calls, *exc.trace]
        report.repair_error = str(exc)
        return
    if receipt is not raw:
        raw.calls.extend(receipt.calls)
        raw.pages.update(receipt.pages)
        raw.model_wait_ms += receipt.model_wait_ms
        raw.elapsed_ms += receipt.elapsed_ms
        raw.startup_ms += receipt.startup_ms
    pending = {row["index"]: row for row in report.unresolved}
    known = {item.url for item in report.items}
    for item in fixes.items:
        index = item.repair_index
        if index is None:
            index = next((i for i, row in pending.items() if row["url"] == item.url), None)
        if index not in pending or item.url in known:
            continue
        report.items.append(item)
        known.add(item.url)
        pending.pop(index)
        report.recovered += 1
    report.unresolved = list(pending.values())
    report.omitted = [row for row in report.omitted if row["index"] in pending]
    if report.unresolved and fixes.reason:
        report.repair_error = fixes.reason


def research(skill, context, feed_items=None):
    with pi.session():
        return _within_session(skill, context, feed_items)


def _within_session(skill, context, feed_items):
    schema = {
        "gpu-reference-price": PriceBatch if "regions" in context else PricingReport,
        "fx-rate": Fixing,
        "industry-news": Bulletin,
    }[skill]
    context = {
        **context,
        "as_of": datetime.now(UTC).isoformat(),
        "response_schema": schema.model_json_schema(mode="serialization"),
    }
    started = time.monotonic()
    try:
        report, raw = infer(skill, context, feed_items)
        if skill == "industry-news":
            repair_news(
                report, raw, context, feed_items, pi.time_budget() - (time.monotonic() - started)
            )
        return report, raw
    except pi.ResearchError as exc:
        if os.getenv("PI_CORRECTIONS", "1") == "0" or str(exc) not in {
            "original_evidence_missing",
            "outside_feed",
            "invalid_research_fields",
            "invalid_agent_response",
            "invalid_batch_response",
            "invalid_product_response",
            "invalid_region_response",
            "missing_quote",
            "missing_usd_cny",
            "source_day_mismatch",
        }:
            raise
        feedback = {
            "validation_error": str(exc),
            "fields": getattr(exc, "fields", []),
            "instruction": "在本次调查中修正列出的字段或引用，必要时重读原文。通过 submit_result 重新提交完整结果。",
        }
        remaining = pi.time_budget() - (time.monotonic() - started)
        if remaining < 1:
            raise pi.ResearchError("agent_timeout", exc.trace) from exc
        try:
            report, result = infer(skill, {**context, "correction": feedback}, feed_items, remaining)
        except pi.ResearchError as retry_error:
            retry_error.trace = exc.trace + retry_error.trace
            raise
        result.calls = exc.trace + result.calls
        result.elapsed_ms = round((time.monotonic() - started) * 1000)
        return report, result


def fetch(url, max_size=MAX_BYTES):
    """Fetch only explicitly supplied feed or media resources, pinning the checked IP."""
    parsed = urlsplit(url)
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.port not in (443, None)
    ):
        raise ValueError("expected_public_https")
    ips = [i[4][0] for i in socket.getaddrinfo(parsed.hostname, 443, type=socket.SOCK_STREAM)]
    if not ips or not all(ipaddress.ip_address(a).is_global for a in ips):
        raise ValueError("non_public_address")
    target = httpx.URL(url).copy_with(host=next((a for a in ips if ":" not in a), ips[0]))
    with (
        httpx.Client(timeout=8, trust_env=False) as client,
        client.stream(
            "GET",
            target,
            headers={"Host": parsed.hostname},
            extensions={"sni_hostname": parsed.hostname},
        ) as response,
    ):
        response.raise_for_status()
        data = bytearray()
        for chunk in response.iter_bytes():
            data.extend(chunk)
            if len(data) > max_size:
                raise ValueError("resource_too_large")
        return bytes(data)


def feed(url):
    parsed = feedparser.parse(fetch(url, 3_000_000))
    if not parsed.version:
        raise ValueError("invalid_feed")
    entries = {}
    for item in parsed.entries:
        link = item.get("link")
        if not link:
            continue
        raw = item.get("summary", "")
        if item.get("content"):
            raw = item.content[0].value
        markup = BeautifulSoup(raw, "html.parser")
        images = [urljoin(link, i["src"]) for i in markup.select("img[src]")]
        images.extend(m["url"] for m in item.get("media_content", []) if m.get("url"))
        images.extend(e["href"] for e in item.enclosures if e.get("type", "").startswith("image/"))
        entries[link] = {
            "id": item.get("id") or link,
            "text": (item.get("title", "") + "\n" + markup.get_text(" ", strip=True))[:4000],
            "published": item.get("published"),
            "images": images[:4],
        }
    return entries


def illustration(item, feed_item, report):
    links = list(feed_item.get("images", []))
    links.extend(url for url in item.image_urls if url in report.pages.get(item.url, ""))
    if not links:
        try:
            head = BeautifulSoup(fetch(item.url, 2_000_000), "html.parser")
            links = [
                urljoin(item.url, n["content"])
                for n in head.select(
                    'meta[property="og:image"][content],meta[name="twitter:image"][content]'
                )
            ]
        except (OSError, ValueError, httpx.HTTPError):
            pass
    for url in list(dict.fromkeys(links))[:2]:
        try:
            yield fetch(url)
        except (OSError, ValueError, httpx.HTTPError):
            continue
