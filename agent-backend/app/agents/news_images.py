"""Collect image references belonging to a single publication for Pi to review."""

import json
import re
from dataclasses import dataclass, field
from html import unescape
from typing import Literal
from urllib.parse import urldefrag, urljoin, urlsplit

import httpx
from bs4 import BeautifulSoup
from bs4.exceptions import ParserRejectedMarkup
from pydantic import BaseModel, ValidationError

from app.domain import media, news_card

from . import pi

ERRORS = (OSError, ValueError, httpx.HTTPError, httpx.InvalidURL, ParserRejectedMarkup)


def absolute(base, raw):
    if not isinstance(raw, str) or not raw.strip():
        return None
    try:
        url = urldefrag(urljoin(base, unescape(raw.strip()) if "&amp;" in raw else raw.strip())).url
        parsed = urlsplit(url)
        if (
            not parsed.hostname
            or parsed.username
            or parsed.password
            or parsed.scheme not in ("http", "https")
            or len(url) > 4096
        ):
            return None
        # Some old pages still use HTTP links. Never downgrade transport.
        return str(httpx.URL(parsed._replace(scheme="https").geturl()))
    except (ValueError, httpx.InvalidURL):
        return None


def _entities(data):
    if isinstance(data, list):
        for obj in data:
            yield from _entities(obj)
    elif isinstance(data, dict):
        yield data
        for key in ("@graph", "mainEntity"):
            if key in data:
                yield from _entities(data[key])


def article_images(data, dates=None, base=""):
    """Resolve article → ImageObject references within this document only."""
    nodes = list(_entities(data))
    objects = {}
    for node in nodes:
        identity = node.get("@id")
        if not isinstance(identity, str) or not (node.get("contentUrl") or node.get("url")):
            continue
        if node.get("@type") and "ImageObject" not in str(node["@type"]):
            continue
        try:
            objects[urljoin(base, identity)] = node
        except ValueError:
            continue
    for node in nodes:
        types = node.get("@type", [])
        if isinstance(types, str):
            types = [types]
        if not isinstance(types, list):
            continue
        article = any(str(t).endswith(("Article", "BlogPosting", "Report")) for t in types)
        if article and dates is not None and node.get("datePublished"):
            dates.append(
                {
                    "field": "datePublished",
                    "value": str(node["datePublished"])[:120],
                    "headline": str(node.get("headline", ""))[:180],
                    "url": str(node.get("url", ""))[:500],
                }
            )
        if not article and not any(str(t).endswith("WebPage") for t in types):
            continue
        for field_name in ("image", "primaryImageOfPage", "thumbnailUrl"):
            images = node.get(field_name, [])
            for image in images if isinstance(images, list) else [images]:
                ref = image.get("@id") if isinstance(image, dict) else image
                if isinstance(ref, str):
                    try:
                        image = objects.get(urljoin(base, ref), image)
                    except ValueError:
                        continue
                    if isinstance(image, str) and image.startswith("#"):
                        continue
                if isinstance(image, str):
                    yield image, ""
                elif isinstance(image, dict):
                    yield image.get("contentUrl") or image.get("url"), image.get("caption")


def srcset(value):
    sizes = []
    for part in (value or "").split(","):
        tokens = part.strip().split()
        if not tokens:
            continue
        try:
            size = float(tokens[1].rstrip("wx")) if len(tokens) > 1 else 1
        except ValueError:
            continue
        sizes.append((size, tokens[0]))
    return [url for _, url in sorted(sizes, reverse=True)]


def parse_page(base, html, dates=None):
    try:
        page = BeautifulSoup(html, "html.parser")
    except (ParserRejectedMarkup, ValueError):
        return
    if tag := page.select_one("base[href]"):
        base = absolute(base, tag["href"]) or base
    if dates is not None:
        for tag in page.select(
            'meta[property="article:published_time"], meta[itemprop="datePublished"], '
            'meta[name="pubdate" i], meta[name="publishdate" i], meta[name="published-date" i], '
            'time[itemprop="datePublished"], article time[datetime], main time[datetime]'
        ):
            value = tag.get("content") or tag.get("datetime") or tag.get_text(strip=True)
            if value:
                dates.append(
                    {
                        "field": str(
                            tag.get("property") or tag.get("name") or tag.get("itemprop") or "time"
                        ),
                        "value": value[:120],
                        "context": tag.parent.get_text(" ", strip=True)[:120]
                        if tag.name == "time"
                        else "",
                    }
                )
    for tag in page.select(
        'meta[property="og:image"],meta[property="og:image:url"],meta[property="og:image:secure_url"],meta[name="twitter:image"],meta[name="twitter:image:src"],meta[itemprop="image"],link[rel="image_src"]'
    ):
        yield base, tag.get("content") or tag.get("href"), "metadata", ""
    graphs = []
    for tag in page.select('script[type="application/ld+json" i]'):
        try:
            graphs.append(json.loads(tag.string or ""))
        except (ValueError, RecursionError):
            continue
    try:
        for url, caption in article_images(graphs, dates, base):
            yield base, url, "article.image", caption
    except (ValueError, RecursionError):
        pass
    for tag in page.select("a[href]"):
        href = tag["href"]
        if (tag.get("type") or "").lower().startswith("image/") or re.search(
            r"\.(?:jpe?g|png|webp|gif)(?:[?#]|$)", href, re.IGNORECASE
        ):
            yield base, href, "attachment", tag.get_text(" ", strip=True) or tag.get("title")
    for tag in page.select("img,amp-img"):
        if (
            tag.find_parent(["nav", "footer"])
            or tag.get("aria-hidden") == "true"
            or tag.get("role") == "presentation"
        ):
            continue
        figure = tag.find_parent("figure")
        caption = figure.find("figcaption") if figure else None
        anchor = tag.find_parent("a")
        label = " ".join(
            str(t)
            for t in (
                tag.get("alt"),
                tag.get("title"),
                caption.get_text(" ", strip=True) if caption else "",
                anchor.get("title") if anchor else "",
            )
            if t
        )
        container = tag.find_parent(["article", "main", "figure", "section", "header", "aside"])
        scope = "inline"
        if container:
            scope = container.name
        if tag.find_parent("aside"):
            scope = "aside"
        parent = tag.parent
        if parent.name == "a":
            parent = parent.parent
        context = parent.get_text(" ", strip=True)[:90] if parent else ""
        if anchor and anchor.get("href"):
            context = " ".join([context, anchor["href"]])
        section = tag.find_parent(["aside", "section"])
        if section and (heading := section.find(["h1", "h2", "h3", "h4"])):
            context = heading.get_text(" ", strip=True)[:60] + " " + context
        details = " ".join(filter(None, (label, context)))[:240]
        for source in tag.parent.select("source") if tag.parent.name == "picture" else []:
            for url in srcset(source.get("data-srcset") or source.get("srcset")):
                yield base, url, scope, details
        for key in ("data-original", "data-src", "data-lazy-src", "data-original-src", "data-url"):
            if tag.get(key):
                yield base, tag[key], scope, details
        for url in srcset(tag.get("data-srcset") or tag.get("srcset")):
            yield base, url, scope, details
        if tag.get("src"):
            yield base, tag["src"], scope, details
    for tag in page.select("article [style],main [style],figure [style]"):
        for match in re.finditer(
            r"""background(?:-image)?\s*:[^;]*?url\(\s*['"]?([^'")]+)""", tag["style"], re.IGNORECASE
        ):
            yield base, match[1].strip(), "background", tag.get("aria-label") or ""


def discover(link, feed, text, dates=None):
    """Keep publication evidence. Never fetch a URL solely because a model wrote it."""
    choices = {}

    def add(base, raw, location, label):
        url = absolute(base, raw)
        if not url:
            return
        if url not in choices:
            choices[url] = {"url": url, "location": location, "label": str(label or "")[:200]}
        elif label and not choices[url]["label"]:
            choices[url]["label"] = str(label)[:200]

    for url in feed.get("images", []):
        add(link, url, "feed", "")
    for url in re.findall(r"!\[[^\]]*\]\(([^\s)]+)", text):
        add(link, url, "markdown", "")
    if re.search(
        r"<(?:a|amp-img|img|meta|script|time|link|article|main|figure)\b", text, re.IGNORECASE
    ):
        for row in parse_page(link, text, dates):
            add(*row)
    return list(choices.values())


@dataclass
class Catalog:
    images: dict = field(default_factory=dict)
    dates: dict = field(default_factory=dict)
    issues: dict = field(default_factory=dict)
    text_only: set = field(default_factory=set)
    reviewed: set = field(default_factory=set)
    editor_checked: set = field(default_factory=set)
    recent_themes: list = field(default_factory=list)

    def extend(self, url, options):
        """Keep selection indices valid when new page evidence arrives."""
        current = self.images.setdefault(url, [])
        seen = {entry["url"] for entry in current}
        for option in options:
            if option["url"] not in seen:
                current.append(option)
                seen.add(option["url"])

    def attach(self, item, source, pages):
        """Only Pi can link an alternate edition to this item, and it must have been read."""
        if not source or source == item.url:
            return
        if page := pages.get(source):
            self.extend(
                item.url, [{**entry, "page_url": source} for entry in discover(source, {}, page)]
            )
        else:
            self.issues.setdefault(item.url, []).append("image_page_unread")


def catalog(items, feed, report):
    """Bind candidate images to receipts. Preserve evidence of incomplete HTML reads."""
    result = Catalog()
    fetched = {url for call in report.calls for url in call.get("read_urls", [])}
    failed = {url for call in report.calls for url in call.get("failed_urls", [])}
    for item in items:
        entry = feed.get(item.url, {})
        dates = []
        if entry.get("published"):
            dates.append({"field": "feed.published", "value": str(entry["published"])[:120]})
        page = report.pages.get(item.url, "")
        result.images[item.url] = discover(item.url, entry, page, dates)
        result.attach(item, getattr(item, "image_page_url", None), report.pages)
        if (item.url in fetched or item.url in failed) and not re.search(
            r"<(?:html|head|body)\b", page, re.IGNORECASE
        ):
            result.text_only.add(item.url)
            if item.url in failed:
                result.issues.setdefault(item.url, []).append("original_page_read_failed")
        result.dates[item.url] = dates
    return result


def candidates(options):
    # Retain full URLs internally, but avoid repeating long CDN signatures in the model input.
    return [
        {
            "index": i,
            **candidate,
            "url": urlsplit(candidate["url"]).netloc + urlsplit(candidate["url"]).path[-160:],
        }
        for i, candidate in enumerate(options)
    ]


def selected(options, indexes):
    return list(
        dict.fromkeys(options[i]["url"] for i in indexes if type(i) is int and 0 <= i < len(options))
    )


ImageState = Literal["selected", "absent", "unverified"]


class Choice(BaseModel):
    index: int
    image_indexes: list[int]
    image_urls: list[str] = []
    image_page_url: str | None = None
    image_state: ImageState | None = None
    theme: str | None = None
    alt: str | None = None
    reason: str


class Review(BaseModel):
    decisions: list[Choice]


def review(items, catalog):
    """One image-only Pi review. Never give Python authority to pick a different photo."""
    if not items:
        return None
    articles = []
    for i, item in enumerate(items):
        previous = {absolute(item.url, url) for url in item.image_urls}
        options = catalog.images.get(item.url, [])
        articles.append(
            {
                "index": i,
                "title": item.title,
                "source_name": item.source_name,
                "summary": item.summary,
                "previous_theme": item.theme,
                "previous_note": item.image_note,
                "previous_state": getattr(item, "image_state", None),
                "url": item.url,
                "text_only": item.url in catalog.text_only,
                "image_candidates": candidates(options),
                "previous_selection": [
                    n for n, option in enumerate(options) if option["url"] in previous
                ],
                "issues": catalog.issues.get(item.url, []),
            }
        )
    request = {
        "articles": articles,
        "themes": news_card.themes(),
        "recent_themes": catalog.recent_themes,
        "response_schema": Review.model_json_schema(),
    }
    try:
        receipt = pi.run("news-images", request)
    except (pi.ResearchError, OSError, ValueError) as exc:
        for item in items:
            catalog.issues.setdefault(item.url, []).append("image_review_unavailable")
        return pi.Report({}, calls=getattr(exc, "trace", []))
    decisions = {}
    for row in receipt.records("decisions", "index"):
        try:
            choice = Choice.model_validate(row, strict=True)
        except ValidationError:
            continue
        decisions[choice.index] = choice
    for i, item in enumerate(items):
        choice = decisions.get(i)
        if not choice:
            catalog.issues.setdefault(item.url, []).append("no_image_decision")
            continue
        options = catalog.images.setdefault(item.url, [])
        approved = selected(options, choice.image_indexes)
        if page := receipt.pages.get(item.url):
            catalog.extend(item.url, discover(item.url, {}, page))
        if choice.image_page_url:
            catalog.attach(item, choice.image_page_url, receipt.pages)
            item.image_page_url = choice.image_page_url
        # URLs are checked again against this article's receipt before any download.
        item.image_urls = list(dict.fromkeys([*approved, *choice.image_urls]))
        item.image_note = choice.reason
        item.image_state = choice.image_state or ("selected" if item.image_urls else None)
        if "theme" in choice.model_fields_set:
            item.theme = choice.theme
        item.alt = choice.alt or "原文配图"
        catalog.reviewed.add(item.url)
    return receipt


def download(urls, fetch, issues=None):
    """A failed, corrupt or tracking image must not mask the next original."""
    saved = set()
    retry = []
    for url in dict.fromkeys(urls):
        try:
            data = fetch(url)
            if data in saved:
                continue
            if not media.usable_source(data):
                if issues is not None:
                    issues.append("unusable_image")
                continue
        except ERRORS as exc:
            status = getattr(getattr(exc, "response", None), "status_code", None)
            if isinstance(exc, (httpx.TimeoutException, httpx.NetworkError)) or status in (
                502,
                503,
                504,
            ):
                retry.append(url)
            if issues is not None:
                issues.append(f"http_{status}" if status else type(exc).__name__)
            continue
        saved.add(data)
        yield data
    if not saved and retry:
        # A transient CDN failure should not cost another model turn.
        for url in retry:
            try:
                data = fetch(url)
                if media.usable_source(data):
                    yield data
                    return
            except ERRORS:
                continue
