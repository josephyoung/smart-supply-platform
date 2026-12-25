"""Collection regressions using only local documents and model receipts."""

from app.agents import news_images, pi, resources, runtime
from app.domain import media
from app.jobs import worker
from app.storage.db import db, get, today


def story(n, **extras):
    return {
        "title": f"Event {n}",
        "source_name": "Press desk",
        "url": f"https://press.example/{n}",
        "source_role": "Issuer",
        "summary": "Release",
        "body": "Article",
        "evidence": "original",
        "published_on": str(today()),
        "publish": True,
        **extras,
    }


def run_news(api):
    job = api.post("/admin/news-runs", json={"source_id": "industry"}).json()["job_id"]
    assert worker.once()
    return api.get("/admin/runs/" + job).json()["result"]


def test_transcript_with_a_note_still_recovers_the_attachment_and_records_its_origin(api, monkeypatch):
    item = story(1, image_note="未核实原图", image_state="absent", theme="cabling.webp")
    url = item["url"]
    image = "https://static.example/a.png"
    original = (media.ASSETS / "inspection.webp").read_bytes()
    fetched = []

    def fetch(link):
        fetched.append(link)
        if link == url:
            return f'<html><article><a href="{image}">Official diagram</a></article></html>'.encode()
        assert link == image
        data = resources.Fetched(original)
        data.url = image
        return data

    def model(skill, context):
        if skill == "industry-news":
            return pi.Report(
                {"items": [item]},
                pages={url: "original"},
                calls=[
                    {"tool": "fetch_content", "failed_urls": [url], "http_errors": {url: 403}},
                    {"tool": "fetch_content", "read_urls": [url]},
                ],
            )
        assert skill == "news-images"
        (entry,) = context["articles"]
        assert entry["previous_note"] == "未核实原图"
        assert entry["image_candidates"][0]["label"] == "Official diagram"
        assert "original_page_read_failed" in entry["issues"]
        return pi.Report(
            {
                "decisions": [
                    {"index": 0, "image_indexes": [0], "alt": "官方示意图", "reason": "原文附件"}
                ]
            }
        )

    monkeypatch.setattr(resources, "fetch", fetch)
    monkeypatch.setattr(pi, "run", model)
    result = run_news(api)
    (saved,) = result["items"]
    assert saved["image_origin"] == "source" and saved["image_reviewed"]
    assert saved["saved_image_urls"] == [image] and fetched == [url, image]
    (article_id,) = result["article_ids"]
    article = api.get(f"/v1/news/{article_id}").json()
    assert article["cover"] in article["markdown"] and article["alt"] == "官方示意图"
    assert api.get(article["cover"]).content == original
    with db() as conn:
        assert get(conn, "SELECT source_url FROM media_link WHERE owner='news'")["source_url"] == image


def test_repeated_theme_is_submitted_as_context_not_automatically_rotated(api, monkeypatch):
    records = [story(n, image_state="absent", image_note="无图", theme="cabling.webp") for n in (1, 2)]
    calls = []

    def model(skill, context):
        calls.append(skill)
        if skill == "industry-news":
            return pi.Report({"items": records}, pages={row["url"]: "original" for row in records})
        assert all("repeated_theme" in row["issues"] for row in context["articles"])
        return pi.Report(
            {
                "decisions": [
                    {"index": 0, "image_indexes": [], "theme": "rack.webp", "reason": "机柜启用"},
                    {"index": 1, "image_indexes": [], "theme": "cabling.webp", "reason": "布线"},
                ]
            }
        )

    monkeypatch.setattr(pi, "run", model)
    result = run_news(api)
    assert calls == ["industry-news", "news-images"]
    assert [row["theme"] for row in result["items"]] == ["rack.webp", "cabling.webp"]
    assert {s["cover"] for s in api.get("/v1/news").json()["items"]} == {
        "/assets/rack.webp",
        "/assets/cabling.webp",
    }


def test_only_article_and_explicitly_verified_syndication_can_supply_images(monkeypatch):
    item = story(4)
    official = "https://org.example/news/4"
    other = "https://org.example/other"
    selected = "https://org.example/banner.jpg"
    pages = {
        official: '<article><amp-img src="/banner.jpg"></amp-img></article>',
        other: '<img src="/other.jpg">',
    }
    from app.agents.bulletin import Dispatch

    entry = Dispatch.model_validate(item)
    catalog = news_images.Catalog()
    monkeypatch.setattr(
        pi,
        "run",
        lambda *_: pi.Report(
            {
                "decisions": [
                    {
                        "index": 0,
                        "image_indexes": [],
                        "image_urls": [selected, other + ".jpg"],
                        "image_page_url": official,
                        "reason": "本篇官方版本",
                    }
                ]
            },
            pages=pages,
        ),
    )
    news_images.review([entry], catalog)
    requested = []
    monkeypatch.setattr(resources, "fetch", lambda u: requested.append(u) or b"")
    list(resources.illustration(entry, catalog))
    assert requested == [selected] and "not_in_article" in catalog.issues[entry.url]
    catalog.attach(entry, "https://unread.example/", pages)
    assert "image_page_unread" in catalog.issues[entry.url]


def test_independent_pi_release_check_handles_mirrors_later_originals_and_missed_decisions(
    api, monkeypatch
):
    records = [
        story(1, title="Translated headline"),
        story(2, title="Issuer release"),
        story(3, title="Issuer release"),
        story(4),
        story(5),
    ]
    pages = {r["url"]: "original" for r in records}
    monkeypatch.setattr(pi, "run", lambda *_: pi.Report({"items": records}, pages=pages))

    def review(context):
        assert len(context["candidates"]) == 5
        assert context["candidates"][0]["source_excerpt"] == "original"
        return pi.Report(
            {
                "decisions": [
                    {"index": 0, "action": "duplicate", "duplicate_of": 1, "reason": "译文"},
                    {"index": 1, "action": "include", "reason": "直接发布方"},
                    {"index": 2, "action": "include", "reason": "标题相同但有独立进展"},
                    {"index": 3, "action": "exclude", "reason": "不符合该来源要求"},
                ]
            }
        )

    monkeypatch.setattr(pi, "review", review)
    result = run_news(api)
    assert result["duplicates"] == 1 and result["added"] == 2
    assert result["duplicate_articles"][0]["duplicate_of"] == records[1]["url"]
    assert result["excluded_count"] == 1 and result["outcome"] == "partial"
    assert result["unresolved"][0]["url"] == records[4]["url"]
    assert {i["url"] for i in api.get("/v1/news").json()["items"]} == {
        records[1]["url"],
        records[2]["url"],
    }

    records[:] = [story(6)]
    pages[records[0]["url"]] = "original"

    def compare_known(context):
        prior = context["known"][0]
        return pi.Report(
            {
                "decisions": [
                    {
                        "index": 0,
                        "action": "duplicate",
                        "duplicate_of": prior["index"],
                        "reason": "已收录",
                    }
                ]
            }
        )

    monkeypatch.setattr(pi, "review", compare_known)
    result = run_news(api)
    assert result["duplicates"] == 1 and result["added"] == 0
    assert api.get("/v1/news").json()["total"] == 2


def test_review_transport_failure_cannot_publish_a_claim_or_hide_existing_news(api, monkeypatch):
    item = story(1)
    monkeypatch.setattr(
        pi, "run", lambda *_: pi.Report({"items": [item]}, pages={item["url"]: "original"})
    )

    def outage(*args):
        raise pi.ResearchError("provider_error")

    monkeypatch.setattr(pi, "review", outage)
    result = run_news(api)
    assert result["outcome"] == "failed" and result["added"] == 0
    assert result["unresolved"][0]["reason"] == "provider_error"
    assert api.get("/v1/news").json()["total"] == 0


def test_release_skill_is_bundled_with_the_industry_profile(tmp_path, monkeypatch):
    monkeypatch.setattr(runtime, "environment", lambda *args, **kw: ("fixture", {}))
    (tmp_path / "web-search.json").write_text("{}", encoding="utf8")
    profile = runtime.profile(tmp_path, "industry-news")
    assert profile.review_path and "duplicate_of" in profile.review_path.read_text(encoding="utf8")
