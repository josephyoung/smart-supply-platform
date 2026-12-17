"""Typed hand-off between Pi's research and the platform."""

import ipaddress
import os
import re
import socket
import time
from datetime import date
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
    evidence: str = Field(min_length=1, max_length=2000)
    market_evidence: Text
    source_quoted_at: date | None = None
    availability: str | None = None
    condition: str | None = None
    tax_shipping: str | None = None


class Candidate(BaseModel):
    url: str
    reason: str


class PricingReport(BaseModel):
    status: Literal["quoted", "missing", "unavailable"]
    reason: str
    candidates: list[Candidate] = []
    quote: Offer | None = None


class Dispatch(BaseModel):
    title: Text
    source_name: Text
    url: str
    published_at: AwareDatetime | None = None
    category_id: str | None = None
    tags: list[str] = []
    summary: str = Field(min_length=1)
    body: str = Field(min_length=1)
    evidence: str = Field(min_length=1, max_length=2000)
    image_urls: list[str] = []
    theme: str | None = None
    alt: str = "资讯配图"
    publish: bool


class Bulletin(BaseModel):
    items: list[Dispatch] = Field(max_length=3)
    reason: str = ""


def matches_amount(amount: Decimal, excerpt):
    """Compare the model's number with literal representations in its own quote."""
    formats = set()
    for fmt in (".2f", ",.2f"):
        whole, cents = format(amount, fmt).split(".")
        for group, sep in [(",", "."), (".", ","), (" ", ","), (" ", "."), ("'", "."), ("", ",")]:
            base = whole.replace(",", group)
            formats.add(base + sep + cents)
            if cents == "00":
                formats.add(base)
    value = " ".join(excerpt.split()).replace("’", "'")
    return any(
        re.search(r"(?<!\d)(?<!\d[.,])" + re.escape(n) + r"(?!\d|[.,]\d)", value) for n in formats
    )


def infer(skill, context, feed_items=None, remaining=None):
    response = pi.run(skill, context) if remaining is None else pi.run(skill, context, remaining)
    pages = response.pages
    if feed_items:
        for url, entry in feed_items.items():
            pages[url] = pages.get(url, "") + "\n" + entry["text"]
    if not pages and not any(not c["error"] for c in response.calls):
        raise pi.ResearchError("research_unavailable", response.calls)
    try:
        if skill == "gpu-reference-price":
            report = PricingReport.model_validate(response.payload)
            if report.status == "unavailable":
                raise pi.ResearchError("upstream_unavailable", response.calls)
            if report.status == "quoted":
                item = report.quote
                if not item:
                    raise pi.ResearchError("missing_quote", response.calls)
                TypeAdapter(HttpUrl).validate_python(item.url)
                response.verify(item.url, item.evidence)
                if not matches_amount(item.amount, item.evidence):
                    raise pi.ResearchError("amount_not_in_excerpt", response.calls)
            else:
                report.quote = None
        else:
            report = Bulletin.model_validate(response.payload)
            for item in report.items:
                TypeAdapter(HttpUrl).validate_python(item.url)
                if context.get("kind") == "rss" and item.url not in context["feed"]:
                    raise pi.ResearchError("outside_feed", response.calls)
                response.verify(item.url, item.evidence)
        return report, response
    except ValueError as exc:
        raise pi.ResearchError("invalid_research_fields", response.calls) from exc


def research(skill, context, feed_items=None):
    started = time.monotonic()
    try:
        return infer(skill, context, feed_items)
    except pi.ResearchError as exc:
        if os.getenv("PI_CORRECTIONS", "1") == "0" or str(exc) not in {
            "original_evidence_missing",
            "outside_feed",
            "invalid_research_fields",
            "amount_not_in_excerpt",
            "invalid_agent_response",
        }:
            raise
        feedback = {
            "validation_error": str(exc),
            "instruction": "只需核实一条实际打开的原始页，复制一小段连续原文。金额要在同一段。",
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
    for item in parsed.entries[:30]:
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
