"""Regression coverage for original photos, fallback art and old title cards."""

from io import BytesIO

import httpx
from PIL import Image

from app.agents import news_images, pi, resources
from app.domain import media, news, news_card
from app.jobs import news_collection, repair_news_images
from app.storage.db import as_json, db, get, many

HOST = "https://press.example"
GRAPH = """
<meta property="og:image" content="/small.jpg">
<script type="application/ld+json">
{"@graph":[{"@type":"NewsArticle","image":{"@id":"#hero"},
 "publisher":{"logo":{"url":"/logo.png"}},"thumbnailUrl":"/thumb.png",
 "datePublished":"2026-12-18"}]}
</script>
<script type="application/ld+json">
[{"@id":"#hero","@type":"ImageObject","contentUrl":"/lead.png","caption":"现场演示"},
 {"@id":"#other","@type":"ImageObject","contentUrl":"/other.jpg"}]
</script>
"""


def photo(url):
    result = resources.Fetched((media.ASSETS / "inspection.webp").read_bytes())
    result.url = url
    return result


def seed(conn, slug, cover, *, alt=news_card.LABEL, source="industry"):
    story = news.Story(
        title="发布会 " + slug,
        source_name="新闻办公室",
        source_id=source,
        url=HOST + "/" + slug,
        markdown="## 摘要\n\n摘要\n\n## 正文\n\n" + news.image_markup(alt, cover) + "\n\n原有正文",
        visible=True,
        cover=cover,
        alt=alt,
        published_on="2026-12-18",
        tags=["人工智能"],
    )
    return news.insert(conn, story, agent=True)[0]


def test_graph_across_scripts_exposes_original_and_not_unrelated_objects():
    dates = []
    options = news_images.discover(HOST + "/story", {}, GRAPH, dates)
    assert [o["url"] for o in options] == [HOST + p for p in ("/small.jpg", "/lead.png", "/thumb.png")]
    assert options[1]["label"] == "现场演示"
    assert dates[0]["value"] == "2026-12-18"
    style = """<main><div style="background-image:url('/stage.png')"></div></main>"""
    assert news_images.discover(HOST, {}, style)[0]["url"] == HOST + "/stage.png"


def test_default_is_a_shared_local_illustration_and_legacy_cards_are_not_public(api):
    data = api.get(news_card.DEFAULT).content
    with Image.open(BytesIO(data)) as image:
        assert image.width >= 960 and image.width > image.height
        image.load()
    with db() as conn:
        old = media.save_image(conn, photo("card"), "legacy-card.webp", "news-card")["url"]
        story = seed(conn, "old-card", old)
        upload = media.save_image(conn, photo("manual"), "manual.webp", "upload")["url"]
        manual = seed(conn, "old-manual", upload)
    public = api.get(f"/v1/news/{story}").json()
    assert public["cover"] == public["body_image"] == news_card.DEFAULT
    assert public["alt"] == news_card.DEFAULT_ALT
    assert old not in public["markdown"] and news_card.LABEL not in public["html"]
    assert old not in public["image_fallbacks"]
    assert api.get(f"/admin/news/{story}").json()["cover"] == old
    assert api.get(f"/v1/news/{manual}").json()["cover"] == upload
    assert news_card.fallback("../rack.webp")[0] == news_card.DEFAULT
    assert news_card.fallback("https://untrusted.example/other.webp")[0] == news_card.DEFAULT
    assert all(media.usable_source((media.ASSETS / asset).read_bytes()) for asset in news_card.themes())


def test_retry_transient_image_without_searching_again():
    attempts = []

    def fetch(url):
        attempts.append(url)
        if len(attempts) == 1:
            raise httpx.ReadTimeout("temporary")
        return photo(url)

    issues = []
    assert list(news_images.download(["lead"], fetch, issues)) == [photo("lead")]
    assert attempts == ["lead", "lead"] and issues == ["ReadTimeout"]


def test_repair_binds_original_to_its_own_article_and_skips_manual_work(api, monkeypatch):
    with db() as conn:
        default = (media.ASSETS / "news-default.webp").read_bytes()
        old = media.save_image(conn, default, "broken-card.webp", "news-card")["url"]
        story = seed(conn, "story", old)
        announcement = seed(conn, "text", old)
        manual = seed(conn, "manual", old, source="manual")
        upload = media.save_image(conn, default, "mine.webp", "upload")["url"]
        protected = seed(conn, "upload", upload)
        entry = {"url": HOST + "/story", "image_urls": [HOST + "/lead.png"]}
        conn.execute(
            "INSERT INTO run(kind,target,version,state,result) VALUES('news','industry',1,'done',%s)",
            (as_json({"items": [entry]}),),
        )
    path = f"/admin/news/{announcement}"
    before = api.get(path).json()
    changed = before["markdown"].replace("原有正文", "人工修订内容")
    assert api.patch(path, json={"expected_version": 1, "markdown": changed}).is_success
    assert api.put(path + "/visibility", json={"expected_version": 2, "visible": False}).is_success
    calls = []

    def fetch(url):
        calls.append(url)
        return {
            HOST + "/story": GRAPH.encode(),
            HOST + "/lead.png": photo(HOST + "/lead.png"),
            HOST + "/text": b"<article>Announcement</article>",
        }[url]

    monkeypatch.setattr(resources, "fetch", fetch)

    def review(skill, context):
        assert skill == "news-images"
        assert [row["url"] for row in context["articles"]] == [HOST + "/text"]
        assert context["articles"][0]["summary"] == "摘要"
        assert context["articles"][0]["source_name"] == "新闻办公室"
        assert "news-trade.webp" in context["themes"]
        return pi.Report(
            {
                "decisions": [
                    {
                        "index": 0,
                        "image_indexes": [],
                        "theme": "news-trade.webp",
                        "reason": "只有文字，采用港口示意图",
                    }
                ]
            }
        )

    monkeypatch.setattr(pi, "run", review)
    assert [r["id"] for r in repair_news_images.repair()] == [story, announcement]
    assert calls == []
    result = repair_news_images.repair(apply=True)
    assert [item["result"] for item in result] == ["source", "illustration"]
    assert sorted(calls) == sorted(HOST + k for k in ("/story", "/lead.png", "/text"))
    assert repair_news_images.repair(apply=True) == []
    row = api.get(f"/v1/news/{story}").json()
    content = api.get(row["cover"])
    assert content.content == photo("lead") and "immutable" in content.headers["cache-control"]
    assert row["cover"] == row["body_image"] and row["cover"] in row["html"]
    assert row["published_on"] == "2026-12-18"
    revised = api.get(path).json()
    assert revised["cover"] == "/assets/news-trade.webp" and revised["alt"].startswith("平台主题配图")
    assert revised["cover"] != old and revised["cover"] in revised["markdown"]
    assert "人工修订内容" in revised["markdown"] and not revised["visible"]
    assert revised["tags"] == before["tags"]
    assert api.get(f"/admin/news/{manual}").json()["cover"] == old
    assert api.get(f"/admin/news/{protected}").json()["cover"] == upload
    assert api.patch(
        f"/admin/news/{story}", json={"title": "人工标题", "expected_version": 2}
    ).is_success
    with db() as conn:
        link = get(conn, "SELECT * FROM media_link WHERE owner_id=%s", (str(story),))
        assert link["source_url"] == HOST + "/lead.png" and link["title"] == "人工标题"


def test_duplicate_files_are_reviewed_by_pi_and_stored_once_with_per_story_urls(api, monkeypatch):
    items = [
        repair_news_images.StoryImage(HOST + "/" + suffix, suffix, [HOST + "/" + suffix + ".jpg"])
        for suffix in ("a", "b")
    ]
    catalog = news_images.Catalog()
    for item in items:
        catalog.images[item.url] = news_images.discover(item.url, {"images": item.image_urls}, "")
    calls = []

    def run(skill, context):
        assert skill == "news-images"
        assert all("same_cover_on_different_articles" in a["issues"] for a in context["articles"])
        assert all(a["previous_selection"] == [0] for a in context["articles"])
        return pi.Report(
            {
                "decisions": [
                    {"index": i, "image_indexes": [0], "reason": "同一场活动的原图"} for i in range(2)
                ]
            }
        )

    monkeypatch.setattr(pi, "run", run)
    monkeypatch.setattr(resources, "fetch", lambda url: calls.append(url) or photo(url))
    photos = news_collection.illustrations(None, items, catalog, set(), pi.Report({}))
    assert len(calls) == 2
    with db() as conn:
        for item, files in zip(items, photos, strict=True):
            sources = {}
            cover = news.save_photos(conn, files, sources=sources)[0]
            ident = seed(conn, item.title, cover, alt="现场")
            media.record_links(conn, "news", ident, item.title, [cover], sources=sources)
        assert get(conn, "SELECT count(*) n FROM media WHERE origin='source'")["n"] == 1
        assert [
            r["source_url"] for r in many(conn, "SELECT * FROM media_link ORDER BY owner_id")
        ] == sorted(calls)
    assert news_collection.shared_covers({HOST + "/next": photos[0]}) >= {HOST + "/next"}


def test_unresolved_only_rechecks_its_own_receipt_and_rejects_other_images(api, monkeypatch):
    items = [
        repair_news_images.StoryImage(HOST + "/story", "报道", []),
        repair_news_images.StoryImage(HOST + "/owner", "校对中", []),
    ]
    catalog = news_images.Catalog(text_only={item.url for item in items})

    def run(skill, context):
        assert skill == "news-images"
        assert [r["url"] for r in context["articles"]] == [items[0].url]
        return pi.Report(
            {
                "decisions": [
                    {
                        "index": 0,
                        "image_indexes": [],
                        "image_urls": [HOST + "/unrelated", HOST + "/lead.png"],
                        "reason": "核实结构化数据",
                        "alt": "活动现场",
                    }
                ]
            },
            pages={items[0].url: GRAPH},
        )

    calls = []
    monkeypatch.setattr(pi, "run", run)
    monkeypatch.setattr(resources, "fetch", lambda url: calls.append(url) or photo(url))
    raw = pi.Report({})
    files = news_collection.illustrations(None, items, catalog, {items[1].url}, raw)
    assert calls == [HOST + "/lead.png"] and items[0].alt == "活动现场"
    assert files == [[photo("lead")], []]
    assert catalog.issues[items[0].url] == ["not_in_article"]


def test_pi_can_retain_reassign_or_explicitly_clear_an_automatic_theme(api, monkeypatch):
    with db() as conn:
        path, alt, origin = news_card.fallback("news-chips.webp")
        ids = [seed(conn, f"review-{n}", path, alt=alt) for n in range(3)]
        conn.execute("UPDATE article SET cover_origin=%s WHERE id=ANY(%s)", (origin, ids))
    monkeypatch.setattr(resources, "fetch", lambda *args: b"<article>Report</article>")

    def decide(skill, context):
        assert all(row["previous_theme"] == "news-chips.webp" for row in context["articles"])
        base = {"image_indexes": [], "reason": "公告没有原图"}
        return pi.Report(
            {
                "decisions": [
                    {**base, "index": 0},
                    {**base, "index": 1, "theme": "news-policy.webp"},
                    {**base, "index": 2, "theme": None},
                ]
            }
        )

    monkeypatch.setattr(pi, "run", decide)
    output = repair_news_images.repair(include_fallbacks=True, apply=True)
    assert [o["result"] for o in output] == ["preserved", "illustration", "default"]
    assert [o["theme"] for o in output] == ["news-chips.webp", "news-policy.webp", None]
    for ident, expected in zip(ids, [path, "/assets/news-policy.webp", news_card.DEFAULT], strict=True):
        row = api.get(f"/v1/news/{ident}").json()
        assert row["cover"] == row["body_image"] == expected and expected in row["markdown"]


def test_unavailable_review_keeps_original_record_repairable(api, monkeypatch):
    with db() as conn:
        old = media.save_image(conn, photo("old"), "old.webp", "news-card")["url"]
        story = seed(conn, "review-failure", old)
    monkeypatch.setattr(resources, "fetch", lambda *args: b"<article>Report</article>")

    def unavailable(*args):
        raise pi.ResearchError("agent_timeout")

    monkeypatch.setattr(pi, "run", unavailable)
    receipt = repair_news_images.repair(apply=True)[0]
    assert receipt["result"] == "preserved" and "image_review_unavailable" in receipt["issues"]
    assert api.get(f"/admin/news/{story}").json()["cover"] == old
    assert api.get(f"/v1/news/{story}").json()["cover"] == news_card.DEFAULT
    assert [r["id"] for r in repair_news_images.repair()] == [story]


def test_badge_repair_is_opt_in_and_idempotent(api, monkeypatch):
    with db() as conn:
        old = news.save_photos(conn, [photo("badge")])[0]
        story = seed(conn, "badge", old, alt="机构")
        edited = seed(conn, "edited", old, alt="机构")
    assert api.patch(
        f"/admin/news/{edited}", json={"title": "人工修订", "expected_version": 1}
    ).is_success
    assert not repair_news_images.repair()
    assert [row["id"] for row in repair_news_images.repair(generic=[story, edited])] == [story]
    monkeypatch.setattr(
        resources, "fetch", lambda url: b'<meta property="og:image" content="badge.png">'
    )

    def run(skill, context):
        assert "confirmed_generic_publisher_badge" in context["articles"][0]["issues"]
        return pi.Report({"decisions": [{"index": 0, "image_indexes": [], "reason": "通用徽标"}]})

    monkeypatch.setattr(pi, "run", run)
    assert repair_news_images.repair(generic=[story, edited], apply=True)[0]["result"] == "default"
    assert not repair_news_images.repair(generic=[story, edited], apply=True)
    assert api.get(f"/admin/news/{edited}").json()["cover"] == old


def test_concurrent_edit_wins_the_race_with_a_repair(api, monkeypatch):
    with db() as conn:
        story = seed(conn, "race", news_card.DEFAULT)
    path = f"/admin/news/{story}"

    def fetch(url):
        assert api.patch(
            path, json={"cover": "/assets/inspection.webp", "expected_version": 1}
        ).is_success
        return b"<article>Announcement</article>"

    monkeypatch.setattr(resources, "fetch", fetch)
    monkeypatch.setattr(pi, "run", lambda *args: pi.Report({"decisions": []}))
    assert repair_news_images.repair(apply=True)[0]["result"] == "preserved"
    assert api.get(path).json()["cover"] == "/assets/inspection.webp"
    assert not repair_news_images.repair()


def test_large_news_cover_has_one_smaller_list_copy_and_preserves_full_detail(api):
    # Use a lossless, oversized source to exercise the same path as a press PNG.
    original = BytesIO()
    with Image.open(media.ASSETS / "inspection.webp") as pic:
        pic.resize((1500, 940)).save(original, format="PNG")
    data = original.getvalue()
    with db() as conn:
        path = news.save_photos(conn, [data])[0]
        ident = seed(conn, "large", path, alt="新闻原图")
        assert news.save_photos(conn, [data]) == [path]
        assert get(conn, "SELECT count(*) n FROM media WHERE origin='news-preview'")["n"] == 1
    row = api.get("/v1/news").json()["items"][0]
    detail = api.get(f"/v1/news/{ident}").json()
    assert detail["cover"] == detail["body_image"] == path
    assert path in detail["markdown"] and api.get(path).content == data
    assert api.get("/admin/news").json()["items"][0]["cover"] == path
    preview = row["cover"]
    assert preview != path and row["image_fallbacks"] == [preview, path, news_card.DEFAULT]
    assert detail["image_fallbacks"] == [path, preview, news_card.DEFAULT]
    response = api.get(preview)
    assert response.headers["content-type"] == "image/webp" and len(response.content) < len(data)
    with Image.open(BytesIO(response.content)) as resized:
        assert resized.width == 960 and resized.height <= 720
        resized.load()
    with db() as conn:
        conn.execute("DELETE FROM media WHERE preview_of=%s", (media.media_id(path),))
    assert api.get("/v1/news").json()["items"][0]["cover"] == path
    assert repair_news_images.previews() == {"candidates": 1, "created": 0}
    assert repair_news_images.previews(apply=True)["created"] == 1
    assert repair_news_images.previews(apply=True)["candidates"] == 0
    assert api.get(f"/admin/news/{ident}").json()["version"] == 1
