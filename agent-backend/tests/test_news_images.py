from io import BytesIO

import httpx
import pytest
from PIL import Image

from app.agents import news_images, pi, resources, runtime
from app.domain import media, news_card
from app.jobs import worker


def test_discovery_uses_final_article_and_retains_caption():
    page = resources.Fetched(b"""
        <meta property="og:image" content="/site-logo.jpg">
        <script type="application/ld+json">
        {"@graph":[{"@type":"NewsArticle","image":{"url":"./lead.jpg"},
                     "publisher":{"logo":{"url":"logo.jpg"}}}]}
        </script>
        <nav><img src="menu.jpg"></nav>
        <article><figure><picture>
          <source srcset="./small.jpg 150w, ./hero.jpg 1200w">
          <img data-src="../story.jpg" src="data:image/gif;base64,test">
        </picture><figcaption>Press conference</figcaption></figure></article>
        <footer><img src="footer.jpg"></footer>
    """)
    page.url = "https://press.example/2026/news/report"
    options = news_images.discover(page.url, {}, page.decode())
    assert [o["url"] for o in options] == [
        "https://press.example/site-logo.jpg",
        "https://press.example/2026/news/lead.jpg",
        "https://press.example/2026/news/hero.jpg",
        "https://press.example/2026/news/small.jpg",
        "https://press.example/2026/story.jpg",
    ]
    assert "Press conference" in options[-1]["label"]
    assert news_images.selected(options, [3, False, -1, 90, 3]) == [options[3]["url"]]


def test_download_skips_missing_tracking_broken_and_duplicate_images():
    tiny = BytesIO()
    Image.new("RGB", (1, 1)).save(tiny, format="PNG")
    a = (media.ASSETS / "inspection.webp").read_bytes()
    b = (media.ASSETS / "exhibit.webp").read_bytes()
    c = (media.ASSETS / "rack.webp").read_bytes()

    def fetch(key):
        if key == "timeout":
            raise httpx.ReadTimeout("timeout")
        return {"tiny": tiny.getvalue(), "bad": b"error", "a": a, "same": a, "b": b, "c": c}[key]

    keys = ["timeout", "bad", "tiny", "a", "same", "b", "c", "b"]
    assert list(news_images.download(keys, fetch)) == [a, b, c]


@pytest.mark.parametrize("delivery", ["final", "draft"])
def test_article_keeps_selected_image_order_and_backups(api, monkeypatch, delivery):
    origin = "https://press.example"
    link = origin + "/report"
    photos = {
        origin + "/" + name: (media.ASSETS / (name + ".webp")).read_bytes()
        for name in ("inspection", "exhibit", "rack")
    }
    page = "source <article>" + "".join(f'<IMG src="{u}">' for u in photos) + "</article>"
    selected = [origin + "/" + name for name in ("rack", "inspection", "exhibit")]

    def run(skill, context):
        if skill == "news-editor":
            return pi.Report(
                {
                    "decisions": [{"index": 0, "action": "include", "reason": "保留已选原图"}],
                    "more": False,
                }
            )
        assert skill == "industry-news"
        item = {
            "title": "发布会",
            "summary": "发布会摘要",
            "body": "现场报道",
            "source_name": "新闻办",
            "url": link,
            "evidence": "source",
            "delivery": delivery,
            "publish": True,
            "image_urls": selected,
            "theme": "news-trade.webp",
        }
        return pi.Report({"items": [item]}, pages={link: page})

    monkeypatch.setattr(pi, "run", run)
    monkeypatch.setattr(resources, "fetch", lambda url, *args: photos[url])
    job = api.post("/admin/news-runs", json={"source_id": "industry"}).json()["job_id"]
    assert worker.once()
    result = api.get("/admin/runs/" + job).json()
    assert result["state"] == "done", result
    assert result["result"]["items"][0]["image_origin"] == "source"
    row = api.get("/v1/news").json()["items"][0]
    fallback = row["image_fallbacks"]
    assert fallback[:2] == [row["cover"], row["body_image"]]
    assert [api.get(p).content for p in fallback[:-1]] == [photos[url] for url in selected]
    assert fallback[-1] == news_card.DEFAULT
    path = f"/admin/news/{row['id']}"
    current = api.get(path).json()
    edited = api.patch(
        path, json={"expected_version": current["version"], "markdown": current["markdown"] + " 补记"}
    ).json()
    assert edited["image_fallbacks"] == fallback
    uses = f"/admin/media/{media.media_id(fallback[2])}/uses"
    assert api.get(uses).json()["items"] == [
        {"owner": "news", "owner_id": str(row["id"]), "title": row["title"]}
    ]
    custom = api.patch(
        path, json={"expected_version": edited["version"], "cover": "/assets/warehouse.webp"}
    ).json()
    assert custom["image_fallbacks"] == [custom["cover"], row["body_image"], news_card.DEFAULT]
    assert api.get(uses).json()["items"] == []


def test_validates_each_redirect_and_keeps_final_url(monkeypatch):
    monkeypatch.setattr(runtime, "web_proxy", lambda: None)
    monkeypatch.setattr(
        resources.socket,
        "getaddrinfo",
        lambda name, *args, **kwargs: [
            (0, 0, 0, "", ("127.0.0.1" if name == "local.example" else "1.1.1.1", 443))
        ],
    )
    client = httpx.Client

    def send(request):
        if request.url.path == "/image":
            assert request.headers["host"] == "static.example"
            return httpx.Response(200, content=b"ok")
        host = "local" if request.url.path == "/bad" else "static"
        return httpx.Response(302, headers={"Location": f"https://{host}.example/image"})

    monkeypatch.setattr(httpx, "Client", lambda **kw: client(transport=httpx.MockTransport(send)))
    assert resources.fetch("https://site.example/start").url == "https://static.example/image"
    with pytest.raises(ValueError, match="non_public_address"):
        resources.fetch("https://site.example/bad")


def test_news_cards_upgrade_to_reviewed_photos_and_preserve_manual_edits(api, monkeypatch):
    url = "https://press.example/news"
    selected = []
    fetched = []
    photos = [(media.ASSETS / name).read_bytes() for name in ("inspection.webp", "exhibit.webp")]

    def fetch(link, *args):
        fetched.append(link)
        return {
            url: b'<meta property="og:image" content="/logo"><article><img src="/dead"><img src="/a"><img src="/b"></article>',
            "https://press.example/dead": b"not an image",
            "https://press.example/a": photos[0],
            "https://press.example/b": photos[1],
        }[link]

    def run(skill, context):
        if skill == "industry-news":
            item = {
                "title": "新闻发布会",
                "source_name": "新闻办",
                "url": url,
                "summary": "摘要",
                "body": "正文内容",
                "evidence": "source",
                "publish": True,
                "delivery": "draft",
                "image_urls": ["https://fake.example/fake.jpg"],
            }
            return pi.Report(
                {"items": [item]},
                pages={
                    url: """source
            <meta property="og:image" content="/logo">
            <article><img src="/dead"><img src="/a"><img src="/b"></article>"""
                },
            )
        assert skill == "news-editor"
        options = context["candidates"][0]["image_candidates"]
        assert [o["url"] for o in options] == ["press.example/" + k for k in ("logo", "dead", "a", "b")]
        return pi.Report(
            {
                "decisions": [
                    {
                        "index": 0,
                        "action": "include",
                        "reason": "核对原文",
                        "image_indexes": selected,
                    }
                ],
                "more": False,
            }
        )

    def collect():
        ident = api.post("/admin/news-runs", json={"source_id": "industry"}).json()["job_id"]
        assert worker.once()
        job = api.get("/admin/runs/" + ident).json()
        assert job["state"] == "done", job
        return job["result"]["items"][0]

    monkeypatch.setattr(resources, "fetch", fetch)
    monkeypatch.setattr(pi, "run", run)
    assert collect()["image_origin"] == "default"
    row = api.get("/v1/news").json()["items"][0]
    assert row["alt"] == news_card.DEFAULT_ALT and row["cover"] == row["body_image"]
    assert fetched == []  # No Python article request and no unapproved image request.
    path = f"/admin/news/{row['id']}"
    old = api.get(path).json()
    edited = api.patch(
        path,
        json={
            "expected_version": old["version"],
            "title": "人工修订",
            "markdown": old["markdown"].replace("正文内容", "人工正文"),
        },
    ).json()
    assert edited["cover"] == old["cover"] and edited["cover"] in edited["markdown"]
    selected.extend([1, 2, 3, 999, "invalid"])
    assert collect()["image_origin"] == "source"
    public = api.get("/v1/news").json()
    assert public["total"] == 1
    item = public["items"][0]
    detail = api.get(f"/v1/news/{item['id']}").json()
    assert detail["title"] == "人工修订" and "人工正文" in detail["markdown"]
    assert item["body_image"] in detail["markdown"] and item["body_image"] in detail["html"]
    assert item["image_fallbacks"] == [item["cover"], item["body_image"], news_card.DEFAULT]
    assert [api.get(p).content for p in item["image_fallbacks"][:2]] == photos
    assert "https://press.example/logo" not in fetched and not any("fake" in u for u in fetched)
    current = api.get(path).json()
    custom = api.patch(
        path,
        json={"expected_version": current["version"], "cover": "/assets/warehouse.webp", "alt": "选图"},
    ).json()
    assert collect()["image_origin"] == "preserved"
    assert api.get(path).json()["cover"] == custom["cover"] == "/assets/warehouse.webp"


def test_rss_late_attachment_only_revisits_missing_original(api, monkeypatch):
    link = "https://news.example/story"
    attachment = ""
    calls = []

    def fetch(url, *args):
        if url == "https://news.example/feed":
            return (
                f'<rss version="2.0"><channel><item><title>Event</title>'
                f"<link>{link}</link>{attachment}</item></channel></rss>"
            ).encode()
        if url == link:
            raise httpx.ReadTimeout("article unavailable")
        assert url == "https://news.example/photo.jpg"
        return (media.ASSETS / "inspection.webp").read_bytes()

    def run(skill, context):
        calls.append(skill)
        if skill == "industry-news":
            return pi.Report(
                {
                    "items": [
                        {
                            "delivery": "draft",
                            "title": "Event",
                            "source_name": "Publisher",
                            "url": link,
                            "summary": "摘要",
                            "body": "正文",
                            "evidence": "Event",
                            "publish": True,
                        }
                    ]
                }
            )
        options = context["candidates"][0]["image_candidates"]
        return pi.Report(
            {
                "decisions": [
                    {
                        "index": 0,
                        "action": "include",
                        "reason": "核对来源",
                        "image_indexes": [o["index"] for o in options if o["location"] == "feed"],
                    }
                ],
                "more": False,
            }
        )

    monkeypatch.setattr(pi, "run", run)
    monkeypatch.setattr(resources, "fetch", fetch)
    source = api.post(
        "/admin/news-sources", json={"kind": "rss", "name": "Feed", "url": "https://news.example/feed"}
    ).json()

    def collect():
        ident = api.post("/admin/news-runs", json={"source_id": source["id"]}).json()["job_id"]
        assert worker.once()
        job = api.get("/admin/runs/" + ident).json()
        assert job["state"] == "done", job
        return job["result"]

    assert collect()["items"][0]["image_origin"] == "default"
    attachment = '<enclosure url="https://news.example/photo.jpg" type="image/jpeg" length="42"/>'
    assert collect()["items"][0]["image_origin"] == "source"
    assert collect()["duplicates"] == 1
    assert calls == ["industry-news", "news-editor"] * 2
    assert api.get("/admin/news").json()["total"] == 1
