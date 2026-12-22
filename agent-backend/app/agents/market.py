"""Translate Pi submissions into the market API contract, preserving original units."""

import re
from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field, HttpUrl, TypeAdapter

from app.domain.prices import Money
from app.storage.db import Text

from . import pi, research, source_review

SKILL = "gpu-reference-price"


class Offer(BaseModel):
    merchant: Text
    source_role: str | None = None
    url: str
    amount: Money
    amount_max: Money | None = None
    evidence_max: str | None = None
    currency: str = Field(pattern="^[A-Z]{3}$")
    unit: Text
    evidence: str = Field(
        min_length=1,
        max_length=2000,
        coerce_numbers_to_str=True,
    )
    market_evidence: str | None = None
    supporting_urls: list[str] = Field(default_factory=list)
    source_quoted_at: date | None = None
    availability: str | None = None
    condition: str | None = None
    tax_shipping: str | None = None


class MarketSample(Offer):
    basis: Text


class Listing(BaseModel):
    merchant: Text
    url: str
    evidence: str | None = None
    source_role: str | None = None
    source_note: str | None = None


class Candidate(BaseModel):
    url: str
    reason: str


class PricingReport(BaseModel):
    status: Literal["quoted", "missing", "unavailable"]
    reason: str
    delivery: Literal["final", "draft"] = "final"
    request_followup: bool = False
    candidates: list[Candidate] = Field(default_factory=list)
    quote: Offer | None = None
    listing: Listing | None = None
    sample: MarketSample | None = None


class RegionalPrice(PricingReport):
    region_id: str


class PriceBatch(BaseModel):
    sku: str
    regions: list[RegionalPrice]


def review_prices(results, raw, context):
    """Apply the Pi review verbatim. Only Pi can place an offer or request further research."""
    single = isinstance(results, PricingReport)
    rows = {context.get("region_id"): results} if single else results
    regions = {r.get("region_id"): r for r in context.get("regions", [context])}
    submitted = []
    supporting = set()
    for key, report in rows.items():
        if (
            isinstance(report, PricingReport)
            and report.delivery == "draft"
            and (offer := report.quote or report.sample)
        ):
            pages = []
            for url in offer.supporting_urls:
                page = {"url": url}
                if url not in supporting:
                    page["source_text"] = source_review.source_text(raw.pages[url])
                    supporting.add(url)
                pages.append(page)
            submitted.append(
                {
                    "region_id": key,
                    "region": regions[key].get("region"),
                    "instruction": regions[key].get("instruction"),
                    "offer": offer.model_dump(mode="json", exclude_none=True),
                    "source_text": source_review.source_text(
                        raw.pages[offer.url], offer.evidence, offer.evidence_max
                    ),
                    "supporting_pages": pages,
                }
            )
    if not submitted:
        return results
    for key, choice in source_review.decide(submitted, raw, context).items():
        report = rows[key]
        report.delivery = "final"
        offer = report.quote or report.sample
        offer.source_role = choice.source_role
        report.reason = choice.reason
        if choice.placement == "quote":
            if not report.quote:
                report.quote = Offer.model_validate(offer.model_dump())
                report.sample = None
                report.status = "quoted"
                report.request_followup = False
            continue
        if choice.placement == "sample":
            report.sample = MarketSample(**offer.model_dump(exclude={"basis"}), basis=choice.reason)
        else:
            if offer is report.sample:
                report.sample = None
            report.candidates.append(Candidate(url=offer.url, reason=choice.reason))
        report.quote = None
        report.status = "missing"
        report.request_followup = choice.request_followup
    return results


def same_number(token, amount):
    """Compare a numeric span with the submitted decimal without choosing a price.

    Only used when a literal excerpt contains additional, non-contiguous text.
    Grouped digits may use spaces, commas, periods or apostrophes. Never strip
    the decimal point from an amount with more precision than supported.
    """
    cents = re.search(r"[.,](\d{1,2})$", token)
    integer = token[: cents.start()] if cents else token
    groups = re.split(r"[., '’]", integer)
    if len(groups) > 1 and (
        len(groups[-1]) != 3
        or not 1 <= len(groups[0]) <= 3
        or any(len(g) not in (2, 3) for g in groups[1:-1])
    ):
        return False
    if cents and cents[0][0] in integer:
        return False
    return Decimal("".join(groups) + ("." + cents[1] if cents else "")) == amount


def price_token(item, raw):
    # Pi selects the amount, unit and currency. Only bind the literal citation to its URL.
    text = " ".join(raw.pages.get(item.url, "").split())
    citation = " ".join(item.evidence.split())
    prefix = r"(?<!\d)(?<!\d[.,])" if citation[:1].isdigit() else ""
    suffix = r"(?![.,]?\d)" if citation[-1:].isdigit() else ""
    if re.search(r"\d", citation) and re.search(prefix + re.escape(citation) + suffix, text):
        # Plain decimals are unambiguous. Pi owns locale, magnitude and sales units.
        if re.fullmatch(r"\d+(?:\.\d{1,2})?", citation) and Decimal(citation) != item.amount:
            raise pi.SubmissionError("amount_evidence_mismatch", raw.calls)
        return item.evidence
    # A citation may span decorative markup or contain a separate condition.
    # Never search for an alternative amount, or choose a different source.
    citation = re.sub(
        r"\*\*|</?(?:sup|strong|b|span|em)(?:\s[^>]*)?>", "", citation, flags=re.IGNORECASE
    )
    for token in re.findall(r"\d+(?:(?:[.,'’]\d+)|(?: \d{3}(?!\d)))*", citation):
        if not same_number(token, item.amount):
            continue
        pattern = r"(?<!\d)(?<!\d[.,])" + re.escape(token) + r"(?![.,]?\d)"
        if re.search(pattern, text):
            return token
    error = pi.SubmissionError("original_evidence_missing", raw.calls)
    error.fields = [{"url": item.url, "excerpt": item.evidence, "page_read": bool(text)}]
    error.source = {"url": item.url, "page_read": bool(text)}
    raise error


def verify_price(item, raw):
    TypeAdapter(HttpUrl).validate_python(item.url)
    item.supporting_urls = list(
        dict.fromkeys(url for url in item.supporting_urls if url != item.url and raw.pages.get(url))
    )
    if item.amount <= 0:
        error = pi.SubmissionError("missing_quote", raw.calls)
        error.fields = [{"loc": ["quote", "amount"], "type": "greater_than", "gt": 0}]
        raise error
    token = price_token(item, raw)
    if token != item.evidence:
        item.market_evidence = "\n".join(filter(None, [item.market_evidence, item.evidence]))
        item.evidence = token
    if item.amount_max is not None:
        if item.amount_max < item.amount or not item.evidence_max:
            raise pi.SubmissionError("invalid_research_fields", raw.calls)
        upper = item.model_copy(update={"amount": item.amount_max, "evidence": item.evidence_max})
        item.evidence_max = price_token(upper, raw)
    return item


def verified_sample(sample, raw):
    if not sample:
        return None
    try:
        return verify_price(MarketSample.model_validate(sample), raw)
    except (ValueError, pi.ResearchError):
        # A broken secondary citation must never suppress a verified primary offer.
        return None


def verified_listing(listing, raw):
    """An optional inquiry link cannot turn a completed no-price result into a failure."""
    if not listing:
        return None
    try:
        item = Listing.model_validate(listing)
        TypeAdapter(HttpUrl).validate_python(item.url)
        if raw.pages.get(item.url):
            # Keep Pi's first-party contact even when its note is a paraphrase.
            # Only an actual excerpt is attributed to the original page.
            if item.evidence and not raw.contains(item.url, item.evidence):
                item.source_note, item.evidence = item.evidence, None
            return item
    except ValueError:
        pass
    return None


def price_result(payload, raw, region_id):
    """Bind the model's choice to this task and to an actual product page."""
    if not isinstance(payload, dict) or payload.get("region_id", region_id) != region_id:
        raise pi.SubmissionError("invalid_region_response", raw.calls)
    # Optional notes are independent of the selected quote.
    notes = payload.get("candidates")
    report = PricingReport.model_validate(
        {
            **payload,
            "candidates": [],
            "listing": verified_listing(payload.get("listing"), raw),
            "sample": verified_sample(payload.get("sample"), raw),
            "quote": payload.get("quote") if payload.get("status") == "quoted" else None,
        }
    )
    if report.status == "unavailable":
        error = research.unavailable(raw)
        error.detail = report.reason
        raise error
    if report.delivery == "draft" and not (report.quote or report.sample):
        raise pi.SubmissionError("review_requires_offer", raw.calls)
    if report.status == "quoted":
        if not report.quote:
            error = pi.SubmissionError("missing_quote", raw.calls)
            error.fields = [{"loc": ["quote"], "type": "missing", "required_for": "quoted"}]
            raise error
        verify_price(report.quote, raw)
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
        "response_keys": {
            "collection": "regions",
            "key": "region_id",
            "expected": [c["region_id"] for c in contexts],
        },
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
    return research.collect(
        SKILL, PriceBatch, regional_results, context, repair=repair_batch, review=review_prices
    )


def repair_batch(results, raw, correct):
    """Let Pi complete rejected records without redoing other markets."""
    rejected = {key: exc for key, exc in results.items() if isinstance(exc, pi.SubmissionError)}
    if not rejected:
        return
    issues = [
        {"region_id": key, "error": str(exc), "fields": getattr(exc, "fields", [])}
        for key, exc in rejected.items()
    ]
    try:
        fixes, receipt = correct({"issues": issues}, keys=list(rejected))
    except pi.ResearchError as exc:
        raw.calls.extend(exc.trace)
        return
    if receipt is not raw:
        raw.include(receipt)
    for key in rejected:
        if not isinstance(fixes[key], pi.ResearchError):
            results[key] = fixes[key]


def regional_results(raw, context):
    # A later malformed checkpoint must not erase valid earlier regions.
    rows = raw.records("regions", "region_id", patch=True, sku=context["product"]["sku"])
    if not rows:
        raise pi.SubmissionError("invalid_batch_response", raw.calls)
    results = {}
    for region in context["regions"]:
        key = region["region_id"]
        matches = [r for r in rows if isinstance(r, dict) and r.get("region_id") == key]
        if len(matches) != 1:
            results[key] = pi.SubmissionError("invalid_region_response", raw.calls)
            continue
        try:
            results[key] = price_result(matches[0], raw, key)
        except ValueError:
            results[key] = pi.SubmissionError("invalid_research_fields", raw.calls)
        except pi.ResearchError as exc:
            results[key] = exc
    return results


def bind(raw, context):
    payload = {}
    for part in raw.submissions or [raw.payload]:
        if part.get("sku") not in (None, context.get("product", {}).get("sku")):
            raise pi.SubmissionError("invalid_product_response", raw.calls)
        if part.get("region_id", context.get("region_id")) != context.get("region_id"):
            raise pi.SubmissionError("invalid_region_response", raw.calls)
        payload.update(part)
    return price_result(payload, raw, context.get("region_id"))


def collect(context):
    return research.collect(SKILL, PricingReport, bind, context, review=review_prices)
