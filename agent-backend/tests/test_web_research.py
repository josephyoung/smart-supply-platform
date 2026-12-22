"""Plugin receipts and PostgreSQL worker integration. Live services are not required."""

import json

import pytest
from test_jobs import RULE, URL, offer, ok

from app.agents import pi, research
from app.domain.prices import AREAS
from app.jobs import worker
from app.storage.db import db


def task(api, job):
    return ok(api.get(f"/admin/runs/{job['id']}"))


def enable(api):
    changes = {k: {"expected_version": 1, "instruction": "采购单价 " + k} for k in AREAS}
    ok(api.patch(RULE, json={"changes": changes}))


def test_plugin_error_is_not_a_completed_empty_search(monkeypatch):
    raw = pi.Report({"status": "missing", "reason": "无结果"})
    event = {
        "toolName": "web_search",
        "result": {"structuredContent": {"queries": [{"error": "HTTP 429 quota exceeded"}]}},
    }
    pi.receipt(raw, event, {"query": "GPU", "token": "ignored"})
    assert raw.calls[0]["error"] and raw.calls[0]["arguments"] == {"query": "GPU"}
    monkeypatch.setattr(pi, "run", lambda *args: raw)
    with pytest.raises(pi.ResearchError, match="search_rate_limited"):
        research.research("gpu-reference-price", {})
    event["result"]["structuredContent"]["queries"] = [
        {"provider": "keenable", "results": [{"url": URL}]}
    ]
    raw.calls.clear()
    pi.receipt(raw, event, {})
    assert raw.calls[0]["providers"] == ["keenable"] and not raw.pages
    raw.payload = offer("123").payload
    with pytest.raises(pi.ResearchError, match="original_evidence_missing"):
        research.research("gpu-reference-price", {})


def test_pi_owns_price_units_and_currency():
    raw = offer("115000", "CNY")
    raw.pages[URL] = "供货商 ¥11.5万 1-9 台，¥11万 10 台起"
    raw.payload["quote"].update(evidence="¥11.5万", unit="台")
    report = research.price_result(raw.payload, raw, "CN_MAINLAND")
    assert report.quote.amount == 115000
    raw.payload["quote"]["url"] = "https://different.example/"
    with pytest.raises(pi.ResearchError, match="original_evidence_missing"):
        research.price_result(raw.payload, raw, "CN_MAINLAND")


def test_empty_or_malformed_candidate_notes_do_not_hide_price():
    raw = offer("123")
    raw.payload["quote"]["evidence"] = 123
    raw.payload["candidates"] = [
        {"url": URL, "reason": "另一种规格"},
        "unstructured note",
        {"url": "https://not-read.example", "reason": "not opened"},
    ]
    result = research.price_result(raw.payload, raw, "EUROPE")
    assert result.quote.amount == 123 and result.quote.evidence == "123"
    assert [n.url for n in result.candidates] == [URL]
    raw.payload["region_id"] = "NORTH_AMERICA"
    with pytest.raises(pi.ResearchError, match="invalid_region_response"):
        research.price_result(raw.payload, raw, "EUROPE")


def test_retry_carries_urls_not_prices_or_inventory(api, monkeypatch):
    enable(api)
    body = {"sku": "l4", "region": "EUROPE"}

    def broken(*args):
        raise pi.ResearchError("agent_timeout", [{"tool": "fetch_content", "read_urls": [URL]}])

    monkeypatch.setattr(pi, "run", broken)
    ok(api.post("/admin/market-runs", json=body))
    assert worker.once()
    ok(api.post("/admin/market-runs", json=body))
    jobs = worker.claim_batch()
    context = worker.prepare(jobs[0])[2]
    assert set(context["product"]) == {"sku", "name", "specs", "series"}
    assert context["previous_links"] == [URL] and context["previous_url"] is None
    assert "USD" in context["convertible_currencies"]
    assert not worker.claim_batch()
    monkeypatch.setattr(
        pi,
        "run",
        lambda *args: pi.Report({"status": "missing", "reason": "无可比价格"}, pages={URL: "no offer"}),
    )
    worker.process_batch(jobs)
    assert task(api, jobs[0])["result"]["status"] == "missing"


def test_batch_and_single_followup_keep_earlier_quotes(api, monkeypatch):
    enable(api)
    ids = ok(api.post("/admin/market-runs", json={"sku": "l4"}))["job_ids"]
    jobs = worker.claim_batch()
    assert {str(job["id"]) for job in jobs} == set(ids) and len(ids) == 4
    assert not worker.claim_batch()
    seen = []

    def model(skill, context):
        seen.append(context)
        assert skill == "gpu-reference-price" and context["product"]["sku"] == "l4"
        if len(seen) > 1:
            assert context["region_id"] == "EUROPE" and URL in context["previous_links"]
            return offer("230")
        assert {r["instruction"] for r in context["regions"]} == {"采购单价 " + key for key in AREAS}
        assert "official_hosts" not in context
        raw = offer("120")
        raw.payload = {
            "sku": "l4",
            "regions": [
                {**raw.payload, "region_id": "NORTH_AMERICA"},
                {
                    "status": "missing",
                    "reason": "只有估价",
                    "region_id": "APAC_EX_CN",
                    "candidates": [{"url": URL, "reason": "估价"}],
                },
                {"status": "unavailable", "reason": "读页失败", "region_id": "EUROPE"},
                {"status": "missing", "reason": "无货", "region_id": "CN_MAINLAND"},
            ],
        }
        ok(
            api.patch(
                RULE,
                json={"changes": {"CN_MAINLAND": {"expected_version": 2, "instruction": "新规则"}}},
            )
        )
        return raw

    monkeypatch.setattr(pi, "run", model)
    worker.process_batch(jobs)
    data = {j["target"]: task(api, j) for j in jobs}
    assert data["CN_MAINLAND"]["state"] == "cancelled"
    assert data["NORTH_AMERICA"]["result"]["status"] == "quoted"
    assert data["APAC_EX_CN"]["result"]["candidates"][0]["reason"] == "估价"
    assert data["EUROPE"]["state"] == "queued"
    retry = worker.claim_batch()
    assert len(retry) == 1 and retry[0]["target"] == "EUROPE"
    worker.process_batch(retry)
    assert len(seen) == 2 and task(api, retry[0])["attempts"] == 2
    rows = ok(api.get("/v1/products/l4/references"))
    assert [r["reference_usd"] for r in rows] == [None, "120.00", "230.00", None]
    with db() as conn:
        assert conn.execute("select count(*) n from observation").fetchone()["n"] == 3


def test_timeout_keeps_receipts_for_followup():
    event = {
        "type": "tool_execution_end",
        "toolName": "web_search",
        "toolCallId": "1",
        "result": {"structuredContent": {"queries": [{"provider": "keenable", "results": [{}]}]}},
    }
    with pytest.raises(pi.ResearchError, match="agent_timeout") as error:
        pi.decode(json.dumps(event).encode() + b'\n{"type":', 1000, partial=True)
    assert error.value.trace[0]["result_count"] == 1


def test_isolated_web_access(monkeypatch, tmp_path):
    for key in pi.MODEL_KEYS:
        monkeypatch.setenv("PI_" + key, "placeholder")
    monkeypatch.setenv("SUPPLY_ADMIN_TOKEN", "never-copy-this")
    _, env = pi.environment(tmp_path)
    assert "SUPPLY_ADMIN_TOKEN" not in env
    assert env["PI_CODING_AGENT_DIR"] == str(tmp_path)
    config = json.loads((tmp_path / "web-search.json").read_text())
    assert config["retrievalOnly"] and config["workflow"] == "none"
    assert len(config["searchRouting"]["providers"]) > 1
    assert not (tmp_path / "mcp.json").exists()


def test_plugin_routing_and_isolated_key(monkeypatch, tmp_path):
    for key in pi.MODEL_KEYS:
        monkeypatch.setenv("PI_" + key, "inference-only")
    monkeypatch.delenv("PI_REMOTE_READER", raising=False)
    monkeypatch.delenv("PI_OPENAI_SEARCH_API_KEY", raising=False)
    _, env = pi.environment(tmp_path, market=True)
    config = json.loads((tmp_path / "web-search.json").read_text())
    assert config["fetchRouting"]["providers"] == ["http", "jina"]
    assert "OPENAI_API_KEY" not in env and env["PI_WEB_ACCESS_RETRIEVAL_ONLY"] == "1"
    monkeypatch.setenv("PI_OPENAI_SEARCH_API_KEY", "search-only")
    monkeypatch.setenv("PI_REMOTE_READER", "0")
    _, env = pi.environment(tmp_path, market=True)
    config = json.loads((tmp_path / "web-search.json").read_text())
    assert config["fetchRouting"]["providers"] == ["http"]
    assert env["OPENAI_API_KEY"] == "search-only" and env["SUPPLY_MODEL_KEY"] == "inference-only"
    assert "PI_WEB_ACCESS_RETRIEVAL_ONLY" not in env
    assert not config["retrievalOnly"] and config["searchRouting"]["providers"][0] == "openai"


def test_regional_commits_survive_interruption_and_corrections():
    events = []
    for i, (key, note) in enumerate([("EUROPE", "a"), ("CN_MAINLAND", "b"), ("EUROPE", "c")]):
        params = {
            "sku": "new-model",
            "regions": [{"region_id": key, "status": "missing", "reason": note}],
        }
        ids = {"toolName": "submit_result", "toolCallId": str(i)}
        events.append({"type": "tool_execution_start", **ids, "args": params})
        events.append({"type": "tool_execution_end", **ids, "result": {"details": {"submitted": True}}})
    data = "\n".join(map(json.dumps, events)) + '\n{"type":'
    raw = pi.decode(data.encode(), 180000, partial=True)
    raw.record(URL, "Single page")
    results, _ = research.regional_results(
        raw, {"product": {"sku": "new-model"}, "regions": [{"region_id": r} for r in AREAS]}
    )
    assert results["CN_MAINLAND"].reason == "b" and results["EUROPE"].reason == "c"
    assert isinstance(results["APAC_EX_CN"], pi.ResearchError)


def test_conditional_sample_keeps_range_out_of_public_offer(api, monkeypatch):
    from app.storage.db import today

    enable(api)
    sample = {
        **offer("30", "EUR").payload["quote"],
        "evidence": "30",
        "amount_max": "50",
        "evidence_max": "50",
        "basis": "20块起，指导价",
    }
    raw = pi.Report(
        {"status": "missing", "reason": "未找到单件价", "sample": sample},
        pages={URL: "20 or more, EUR 30–50"},
    )
    monkeypatch.setattr(pi, "run", lambda *args: raw)
    ok(api.post("/admin/market-runs", json={"sku": "l4", "region": "EUROPE"}))
    assert worker.once()
    route = "/products/l4/references"
    day = f"/admin/fx/{today()}"
    ok(api.put(day, json={"rate": "7", "expected_version": 0}))
    ok(api.put(day + "/cross/EUR", json={"usd_per_unit": "1.2", "source": "manual"}))
    row = ok(api.get("/admin" + route))[2]
    assert row["status"] == "missing" and row["reference_usd"] is None
    data = row["market_sample"]
    assert (data["reference_usd"], data["reference_usd_max"]) == ("36.00", "60.00")
    assert (data["reference_cny"], data["reference_cny_max"]) == ("252.00", "420.00")
    ok(api.put(day, json={"rate": "8", "expected_version": 1}))
    assert ok(api.get("/admin" + route))[2]["market_sample"]["reference_cny_max"] == "480.00"
    public = ok(api.get("/v1" + route))[2]
    assert public["reference_usd"] is None and "market_sample" not in public
    assert not research.verified_sample({**sample, "evidence_max": "55"}, raw)


def test_market_rate_dependency_only_on_real_collection(api):
    from app.storage.db import today

    enable(api)
    with db() as conn:
        conn.execute("UPDATE market_rule SET due=now()+interval '1 day'")
        conn.execute("UPDATE fx_schedule SET enabled=false, due=NULL")
    ok(api.post("/admin/market-runs", json={"sku": "l4", "preview": True}))
    worker.tick()
    with db() as conn:
        assert not conn.execute("SELECT 1 FROM run WHERE kind='fx'").fetchone()
    # Partial, manually entered rates are preserved, but cannot cover other currencies.
    day = f"/admin/fx/{today()}"
    ok(api.put(day, json={"rate": "7", "expected_version": 0}))
    ok(api.put(day + "/cross/EUR", json={"usd_per_unit": "1.2", "source": "manual"}))
    ok(api.post("/admin/market-runs", json={"sku": "l4"}))
    worker.tick()
    worker.tick()
    task = worker.claim()
    assert task["kind"] == "fx" and task["target"] == today().isoformat()
    with db() as conn:
        conn.execute(
            "UPDATE run SET state='done',finished=clock_timestamp() WHERE id=%s", (task["id"],)
        )
    worker.tick()
    with db() as conn:
        assert len(conn.execute("SELECT 1 FROM run WHERE kind='fx'").fetchall()) == 1
        assert not conn.execute("SELECT enabled FROM fx_schedule").fetchone()["enabled"]
