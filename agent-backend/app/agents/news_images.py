"""Collect image references belonging to a single publication for Pi to review."""

import json
import re
from dataclasses import dataclass, field
from urllib.parse import urldefrag, urljoin, urlsplit

import httpx
from bs4 import BeautifulSoup
from bs4.exceptions import ParserRejectedMarkup

from app.domain import media

ERRORS = (OSError, ValueError, httpx.HTTPError, httpx.InvalidURL, ParserRejectedMarkup)


def absolute(base, raw):
    if not isinstance(raw, str) or not raw.strip():
        return None
    try:
        url = urldefrag(urljoin(base, raw.strip())).url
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
        return parsed._replace(scheme="https").geturl()
    except ValueError:
        return None


def article_images(data, dates=None):
    """Read image fields only on the article object, never publisher.logo."""
    if isinstance(data, list):
        for obj in data:
            yield from article_images(obj, dates)
    if not isinstance(data, dict):
        return
    for key in ("@graph", "mainEntity"):
        if key in data:
            yield from article_images(data[key], dates)
    types = data.get("@type", [])
    if isinstance(types, str):
        types = [types]
    if not isinstance(types, list) or not any(
        str(t).endswith(("Article", "BlogPosting", "Report")) for t in types
    ):
        return
    if dates is not None and data.get("datePublished"):
        dates.append(
            {
                "field": "datePublished",
                "value": str(data["datePublished"])[:120],
                "headline": str(data.get("headline", ""))[:180],
                "url": str(data.get("url", ""))[:500],
            }
        )
    images = data.get("image", [])
    for image in images if isinstance(images, list) else [images]:
        if isinstance(image, str):
            yield image, ""
        if isinstance(image, dict):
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
    for tag in page.select('script[type="application/ld+json"]'):
        try:
            for url, caption in article_images(json.loads(tag.string or ""), dates):
                yield base, url, "article.image", caption
        except (ValueError, RecursionError):
            continue
    for tag in page.select("img"):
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
    if re.search(r"<(?:img|meta|script|time|link)\b", text, re.IGNORECASE):
        for row in parse_page(link, text, dates):
            add(*row)
    return list(choices.values())


@dataclass
class Catalog:
    images: dict = field(default_factory=dict)
    dates: dict = field(default_factory=dict)


def catalog(items, feed, report):
    """Bind images to the same feed or page that Pi read. Never re-download the HTML."""
    result = Catalog()
    for item in items:
        entry = feed.get(item.url, {})
        dates = []
        if entry.get("published"):
            dates.append({"field": "feed.published", "value": str(entry["published"])[:120]})
        result.images[item.url] = discover(item.url, entry, report.pages.get(item.url, ""), dates)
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


def download(urls, fetch):
    """A failed, corrupt or tracking image must not mask the next original."""
    saved = set()
    for url in dict.fromkeys(urls):
        try:
            data = fetch(url)
            if data in saved or not media.usable_source(data):
                continue
        except ERRORS:
            continue
        saved.add(data)
        yield data
