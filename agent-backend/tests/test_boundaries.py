import json

import pytest
from test_jobs import PRICES, URL, configure, execute, job, offer, ok

from app.agents import market, pi, resources
from app.storage.db import db, today


def test_unchanged_fields_and_fx_history(api, monkeypatch):
    configure(api)
    assert ok(api.get(PRICES))[2]["status"] == "awaiting_collection"
    fx = f"/admin/fx/{today()}"
    ok(api.put(fx, json={"rate": "7.1200", "expected_version": 0}))
    monkeypatch.setattr(pi, "run", lambda *args: offer("10"))
    execute(api, job(api))
    before = ok(api.get(PRICES))
    changes = {
        r["region"]: {"expected_version": r["version"], "value": r["reference_usd"]} for r in before
    }
    assert ok(api.patch(PRICES, json={"changes": changes})) == before
    ok(api.put(fx, json={"rate": "7.0000", "expected_version": 1}))
    assert ok(api.get(PRICES))[2]["reference_cny"] == "70.00"
    snapshot = ok(api.get(PRICES + "/EUROPE/history"))[0]["evidence"]["fx_at_collection"]
    assert snapshot["version"] == 1 and snapshot["rate"] == "7.1200"
    changes["EUROPE"]["mode"] = "manual"
    assert ok(api.patch(PRICES, json={"changes": changes}))[2]["mode"] == "manual"
    changes["CN_MAINLAND"]["value"] = "20"
    assert api.patch(PRICES, json={"changes": changes}).status_code == 409
    assert ok(api.get(PRICES))[0]["reference_usd"] is None


def test_model_rate_limit_and_bounded_correction(monkeypatch):
    record = {
        "type": "message_end",
        "message": {"role": "assistant", "stopReason": "error", "errorMessage": "HTTP 429 rate limit"},
    }
    with pytest.raises(pi.ResearchError, match="rate_limited"):
        pi.decode(json.dumps(record).encode(), 1)
    seen = []

    def model(skill, context, timeout=None):
        seen.append(timeout)
        if timeout:
            return offer("250")
        broken = offer("222")
        broken.pages[URL] = "USD 111"
        return broken

    monkeypatch.setattr(pi, "run", model)
    monkeypatch.setenv("PI_TIMEOUT", "20")
    monkeypatch.setenv("PI_CORRECTIONS", "1")
    report, _ = market.collect({})
    assert report.quote.amount == 250 and len(seen) == 2 and 0 < seen[-1] <= 20
    monkeypatch.setenv("PI_CORRECTIONS", "0")
    with pytest.raises(pi.ResearchError, match="original_evidence_missing"):
        market.collect({})


def test_news_body_and_legacy_fallback(api):
    doc = {
        "source_id": "source",
        "url": "https://example.org/news",
        "title": "标题",
        "source_name": "官方",
        "markdown": "## 摘要\n\n摘要\n\n## 正文\n\n![图](/assets/rack.webp)",
        "visible": True,
    }
    assert api.post("/admin/news", json=doc).status_code == 422
    doc["markdown"] += "\n\n正文文本"
    doc["cover"] = "/assets/inspection.webp"
    ok(api.post("/admin/news", json=doc))
    first = ok(api.get("/v1/news/1"))
    assert first["image_fallbacks"] == [
        first["cover"],
        first["body_image"],
        "/assets/news-default.webp",
    ]
    with db() as c:
        c.execute("UPDATE article SET markdown='保留人工文字',cover=NULL WHERE id=1")
    legacy = ok(api.get("/v1/news/1"))
    assert legacy["body_image"] == "/assets/news-default.webp" and "保留人工文字" in legacy["markdown"]
    assert "![资讯配图]" in legacy["markdown"]
    assert ok(api.get("/admin/news/1"))["original_markdown"] == "保留人工文字"


def test_news_during_edit_and_classification_change(api, monkeypatch):
    url = "/admin/news-runs"

    def run():
        return execute(api, ok(api.post(url, json={"source_id": "industry"}))["job_id"])

    calls = []

    def model(skill, context):
        if skill == "news-images":
            (candidate,) = context["articles"]
            assert "not_in_article" in candidate["issues"]
            assert candidate["image_candidates"] == []
            return pi.Report(
                {"decisions": [{"index": 0, "image_indexes": [], "reason": "没有可核实配图"}]}
            )
        assert skill == "industry-news"
        if calls:
            ok(
                api.patch(
                    "/admin/news/1", json={"title": "人工标题", "expected_version": 1, "tags": ["人工"]}
                )
            )
            ok(api.put("/admin/news/1/visibility", json={"expected_version": 2, "visible": False}))
        else:
            ok(
                api.patch(
                    "/admin/news-categories/compute", json={"enabled": False, "expected_version": 1}
                )
            )
        calls.append(skill)
        return pi.Report(
            {
                "items": [
                    {
                        "title": "来源标题",
                        "source_name": "消息",
                        "url": URL,
                        "summary": "概要",
                        "body": "内容",
                        "category_id": "compute",
                        "publish": True,
                        "theme": "exhibit.webp",
                        "evidence": "article",
                        "image_urls": [URL + "/missing"],
                    }
                ]
            },
            pages={URL: "article " + URL + "/missing"},
        )

    monkeypatch.setattr(pi, "run", model)

    def failed(*args):
        raise OSError("failed image")

    monkeypatch.setattr(resources, "fetch", failed)
    assert run()["result"]["added"] == 1
    row = ok(api.get("/v1/news/1"))
    assert row["category_id"] is None and row["cover"] == "/assets/news-default.webp"
    assert row["alt"] == "平台默认插图" and row["cover"] == row["body_image"]
    assert run()["result"]["duplicates"] == 1
    latest = ok(api.get("/admin/news/1"))
    assert latest["title"] == "人工标题" and latest["tags"] == ["人工"] and not latest["visible"]
    assert api.get("/v1/news/1").status_code == 404
