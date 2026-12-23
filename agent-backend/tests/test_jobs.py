import json
from datetime import timedelta

import pytest

from app.agents import pi, resources
from app.jobs import worker
from app.storage.db import ROOT, db, today

RULE = "/admin/market-rules"
PRICES = "/admin/products/h100/references"
SKU = {"sku": "h100", "region": "EUROPE"}
URL = "https://merchant.example/item"


def ok(res):
    assert res.is_success, res.text
    return res.json()


def configure(api, version=1):
    return ok(
        api.patch(
            RULE,
            json={
                "changes": {
                    "EUROPE": {"expected_version": version, "instruction": f"第{version}次规则"}
                }
            },
        )
    )


def job(api, payload=SKU):
    return ok(api.post("/admin/market-runs", json=payload))["job_id"]


def execute(api, ident):
    assert worker.once()
    return ok(api.get("/admin/runs/" + ident))


def offer(amount, currency="USD"):
    page = f"A merchant lists {amount} {currency}"
    quote = {
        "currency": currency,
        "amount": amount,
        "merchant": "test",
        "unit": "card",
        "url": URL,
        "evidence": page,
        "market_evidence": "Local offer",
    }
    return pi.Report(
        {"status": "quoted", "quote": quote, "reason": "agent chose a listing"}, pages={URL: page}
    )


def test_agent_task_lifecycle(api, monkeypatch):
    assert api.post("/admin/market-runs", json=SKU).status_code == 409
    configure(api)
    seen = []

    def run(skill, context):
        seen.append(context)
        return offer("120")

    monkeypatch.setattr(pi, "run", run)
    ident = job(api)
    assert job(api) == ident
    assert execute(api, ident)["state"] == "done"
    assert seen[0]["product"]["sku"] == "h100" and "第1次" in seen[0]["instruction"]
    prior = ok(api.get(PRICES))[2]
    assert prior["reference_usd"] == "120.00"
    configure(api, 2)
    retained = ok(api.get(PRICES))[2]
    assert retained["reference_usd"] == "120.00"
    assert retained["quote_rule_version"] == prior["rule_version"] == 2
    assert retained["rule_version"] == 3
    execute(api, job(api, {**SKU, "preview": True}))
    assert ok(api.get(PRICES))[2] == retained
    assert ok(api.get("/v1/products/h100/references"))[2]["collected_at"] == prior["collected_at"]
    ok(api.patch(PRICES, json={"changes": {"EUROPE": {"expected_version": 0, "value": "200"}}}))
    execute(api, job(api))
    assert "第2次" in seen[-1]["instruction"]
    assert ok(api.get(PRICES))[2]["reference_usd"] == "200.00"
    ok(api.patch(PRICES, json={"changes": {"EUROPE": {"expected_version": 1, "mode": "auto"}}}))
    replaced = ok(api.get(PRICES))[2]
    assert replaced["reference_usd"] == "120.00"
    assert replaced["quote_rule_version"] == replaced["rule_version"] == 3
    monkeypatch.setattr(pi, "run", lambda *a: offer("700", "CNY"))
    execute(api, job(api))
    ok(api.put("/admin/fx/" + str(today()), json={"rate": "7", "expected_version": 0}))
    assert ok(api.get(PRICES))[2]["reference_usd"] == "100.00"

    def failed(*args):
        raise pi.ResearchError("agent_timeout")

    monkeypatch.setattr(pi, "run", failed)
    ident = job(api)
    assert execute(api, ident)["state"] == "failed"
    row = ok(api.get(PRICES))[2]
    assert row["reference_usd"] == "100.00" and row["refresh_status"] == "failed"
    retry = ok(api.post("/admin/runs/" + ident + "/retry"))["job_id"]
    monkeypatch.setattr(
        pi,
        "run",
        lambda *a: pi.Report({"status": "missing", "reason": "只有整机"}, pages={URL: "whole server"}),
    )
    assert execute(api, retry)["state"] == "done"
    retained = ok(api.get(PRICES))[2]
    assert retained["status"] == "fresh" and retained["refresh_status"] == "missing"
    assert retained["needs_refresh"] and retained["reference_usd"] == "100.00"
    assert retained["collected_at"] == row["collected_at"] and retained["failure"] is None
    assert ok(api.get(PRICES + "/EUROPE/history"))[0]["state"] == "missing"


def test_rule_race_evidence_and_expiry(api, monkeypatch):
    configure(api)

    def race(*args):
        configure(api, 2)
        return offer("100")

    monkeypatch.setattr(pi, "run", race)
    assert execute(api, job(api))["state"] == "cancelled"
    invalid = offer("100")
    invalid.pages = {URL: "unrelated"}
    monkeypatch.setattr(pi, "run", lambda *args: invalid)
    assert execute(api, job(api))["state"] == "failed"
    assert ok(api.get(PRICES))[2]["reference_usd"] is None
    monkeypatch.setattr(pi, "run", lambda *a: offer("200", "EUR"))
    execute(api, job(api))
    assert ok(api.get(PRICES))[2]["conversion_status"] == "missing_cross_rate"
    ok(api.put(f"/admin/fx/{today()}/cross/EUR", json={"source": "fixture", "usd_per_unit": "1.2"}))
    assert ok(api.get(PRICES))[2]["reference_usd"] == "240.00"
    with db() as c:
        c.execute("UPDATE observation SET expires=now()- interval '1 hour'")
    assert ok(api.get(PRICES))[2]["status"] == "expired"


def test_native_receipt_isolation():
    url2 = "https://b.example/gpu"
    events = [
        {"type": "tool_execution_start", "toolCallId": "a", "args": {"urls": [URL, url2]}},
        {
            "type": "tool_execution_end",
            "toolName": "fetch_content",
            "toolCallId": "a",
            "result": {
                "structuredContent": {
                    "urls": [
                        {"url": URL, "content": "USD 230"},
                        {"url": url2, "content": "USD 240"},
                        {"url": "https://unrequested.example", "content": "USD 999"},
                    ]
                }
            },
        },
        {
            "type": "message_end",
            "message": {"role": "assistant", "content": [{"type": "text", "text": "{}"}]},
        },
    ]
    result = pi.decode(b"\n".join(json.dumps(r).encode() for r in events), 100)
    result.verify(URL, "USD 230")
    with pytest.raises(pi.ResearchError):
        result.verify(URL, "USD 240")
    assert set(result.pages) == {URL, url2}


def test_news_worker_and_rss(api, monkeypatch):
    cat = ok(api.post("/admin/news-categories", json={"name": "新类", "description": "新描述"}))
    selected = []

    def mock(skill, context):
        if skill == "news-images":
            (candidate,) = context["articles"]
            assert candidate["url"] == URL
            assert candidate["image_candidates"][0]["location"] == "feed"
            return pi.Report(
                {"decisions": [{"index": 0, "image_indexes": [0], "reason": "本篇 RSS 附图"}]}
            )
        assert skill == "industry-news"
        selected.extend(context["categories"])
        return pi.Report(
            {
                "items": [
                    {
                        "title": "New",
                        "source_name": "Example",
                        "url": URL,
                        "tags": ["a"],
                        "summary": "摘要",
                        "body": "正文",
                        "category_id": cat["id"],
                        "evidence": "Real news",
                        "publish": True,
                    }
                ]
            }
        )

    monkeypatch.setattr(pi, "run", mock)

    def feed(url, *args):
        if "image" in url:
            return (ROOT / "assets/inspection.webp").read_bytes()
        return f'<rss version="2.0"><channel><item><guid isPermaLink="false">guid-1</guid><link>{URL}</link><title>Real news</title><enclosure url="https://example.org/image" length="1" type="image/webp"/></item></channel></rss>'.encode()

    monkeypatch.setattr(resources, "fetch", feed)
    source = ok(
        api.post(
            "/admin/news-sources",
            json={"name": "Feed", "kind": "rss", "url": "https://news.example/feed"},
        )
    )

    def run():
        ident = ok(api.post("/admin/news-runs", json={"source_id": source["id"]}))["job_id"]
        return execute(api, ident)

    assert run()["result"]["added"] == 1
    assert run()["result"]["added"] == 0
    assert any(c["id"] == cat["id"] and c["description"] == "新描述" for c in selected)
    row = ok(api.get("/v1/news"))["items"][0]
    assert row["category_id"] == cat["id"] and row["cover"].startswith("/media/")
    assert api.get(row["body_image"]).content == (ROOT / "assets/inspection.webp").read_bytes()
    assert row["cover"] in ok(api.get("/v1/news/" + str(row["id"])))["markdown"]


def test_scheduler_and_recovery(api, monkeypatch):
    configure(api)
    with db() as conn:
        conn.execute("UPDATE fx_schedule SET due=now()")
    worker.tick()
    worker.tick()
    queue = ok(api.get("/admin/runs"))["items"]
    assert len(queue) == 12
    assert sum(j["kind"] == "fx" for j in queue) == 1
    taken = worker.claim()
    with db() as c:
        c.execute("UPDATE run SET deadline=now()- %s WHERE id=%s", (timedelta(seconds=2), taken["id"]))
    recovered = worker.claim()
    assert taken["id"] == recovered["id"] and taken["lease"] != recovered["lease"]


def test_model_missing(api, monkeypatch):
    for name in ("PI_API_KEY", "API_KEY"):
        monkeypatch.delenv(name, raising=False)
    configure(api)
    assert execute(api, job(api))["result"]["reason"] == "missing_model_configuration"
