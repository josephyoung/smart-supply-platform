"""I/O for declared RSS endpoints and source attachments. No discovery or editorial policy."""

import ipaddress
import socket
from urllib.parse import urlsplit

import feedparser
import httpx
from bs4 import BeautifulSoup

from app.domain.media import MAX_BYTES

from . import news_images, runtime


class Fetched(bytes):
    """Preserve the final document URL for relative links after redirects."""

    url: str


def fetch(url, max_size=MAX_BYTES):
    """Validate each hop, pin direct connections, and honor the local Pi proxy."""
    proxy = runtime.web_proxy()
    # Only use the trusted local web connection, never a proxy from article data.
    if proxy and urlsplit(proxy).hostname not in {"localhost", "127.0.0.1", "::1"}:
        proxy = None
    target = httpx.URL(url)
    with httpx.Client(timeout=8, trust_env=False, proxy=proxy) as client:
        for _ in range(5):
            if (
                target.scheme != "https"
                or not target.host
                or target.userinfo
                or target.port not in (443, None)
            ):
                raise ValueError("expected_public_https")
            host = target.raw_host.decode("ascii")
            ips = [i[4][0] for i in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)]
            if not ips or not all(
                ipaddress.ip_address(a).is_global and not ipaddress.ip_address(a).is_multicast
                for a in ips
            ):
                raise ValueError("non_public_address")
            # A local HTTPS tunnel needs the hostname for CONNECT and certificate
            # validation. Direct requests keep the exact validated address.
            endpoint = (
                target
                if proxy
                else target.copy_with(host=next((a for a in ips if ":" not in a), ips[0]))
            )
            with client.stream(
                "GET", endpoint, headers={"Host": host}, extensions={"sni_hostname": host}
            ) as response:
                if response.is_redirect and response.headers.get("location"):
                    target = target.join(response.headers["location"])
                    continue
                response.raise_for_status()
                data = bytearray()
                for chunk in response.iter_bytes():
                    data.extend(chunk)
                    if len(data) > max_size:
                        raise ValueError("resource_too_large")
                result = Fetched(data)
                result.url = str(target)
                return result
    raise ValueError("too_many_redirects")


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
        images = [url for _, url, _, _ in news_images.parse_page(link, raw)]
        images.extend(
            m["url"]
            for m in item.get("media_content", [])
            if m.get("url") and m.get("type", "image/").startswith("image/")
        )
        images.extend(m["url"] for m in item.get("media_thumbnail", []) if m.get("url"))
        images.extend(e["href"] for e in item.enclosures if e.get("type", "").startswith("image/"))
        entries[link] = {
            "id": item.get("id") or link,
            "text": (item.get("title", "") + "\n" + markup.get_text(" ", strip=True))[:4000],
            "published": item.get("published"),
            "images": list(
                dict.fromkeys(u for val in images if (u := news_images.absolute(link, val)))
            ),
        }
    return entries


def illustration(item, catalog, cache=None):
    """Only download reviewed references from this article's own catalog."""
    allowed = {row["url"] for row in catalog.images.get(item.url, [])}
    issues = catalog.issues.setdefault(item.url, [])
    selected = []
    for raw in item.image_urls:
        url = news_images.absolute(item.url, raw)
        if url in allowed:
            selected.append(url)
        else:
            issues.append("not_in_article")

    def read(url):
        if cache is None:
            return fetch(url)
        if url not in cache:
            cache[url] = fetch(url)
        return cache[url]

    yield from news_images.download(selected, read, issues)
