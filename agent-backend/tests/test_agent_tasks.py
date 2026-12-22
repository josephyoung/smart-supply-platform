from datetime import timedelta

import pytest
from test_jobs import URL, configure, execute, job, offer, ok

from app.agents import bulletin as news_agent
from app.agents import events as receipts
from app.agents import market, pi, rates, runtime
from app.jobs import scheduling, worker
from app.storage.db import db, today


def fixing():
    return pi.Report(
        {
            "status": "quoted",
            "reason": "原文",
            "source_day": today().isoformat(),
            "url": URL,
            "rates": [
                {"units": "100", "base": "USD", "quote": "CNY", "value": "700.00"},
                {"units": 100, "base": "JPY", "quote": "CNY", "value": "4.20"},
                {"base": "CNY", "quote": "KRW", "value": "200"},
                {"base": "EUR", "quote": "USD", "value": "1.1"},
            ],
        },
        pages={URL: "USD 700.00 JPY 4.20 KRW 200 EUR 1.1"},
    )


def submit(api, **kw):
    return ok(api.post("/admin/fx-runs", json=kw))["job_id"]


def test_auto_fx_preview_manual_and_history(api, monkeypatch):
    path = f"/admin/fx/{today()}"

    def model(skill, context):
        assert skill == "fx-rate" and context["day"] == str(today())
        assert "rates" in context["response_schema"]["properties"]
        return fixing()

    monkeypatch.setattr(pi, "run", model)
    preview = execute(api, submit(api, preview=True))["result"]
    assert preview["rate"] == "7.0000" and preview["cross_rates"]["JPY"] == "0.0060000000"
    assert preview["cross_rates"]["KRW"] == "0.0007142857"
    assert ok(api.get(path))["version"] == 0
    with db() as conn:
        assert not conn.execute("SELECT * FROM cross_rate").fetchall()
    ident = submit(api)
    assert submit(api) == ident
    assert execute(api, ident)["result"]["applied"] == "updated"
    assert execute(api, submit(api))["result"]["applied"] == "unchanged"
    row = ok(api.get(path))
    assert row["origin"] == "auto" and row["run_id"] == ident and row["source_url"] == URL
    assert row["version"] == 1
    assert ok(api.get(path + "/history")) == [row]
    ok(api.put(path, json={"rate": "8", "expected_version": 1}))
    cross = ok(api.put(path + "/cross/JPY", json={"usd_per_unit": "0.007", "source": "手动"}))
    assert cross["origin"] == "manual" and cross["run_id"] is None
    again = execute(api, submit(api))["result"]
    assert again["applied"] == "manual_preserved" and "JPY" not in again["applied_crosses"]
    assert again["adopted"]["rate"] == "8.0000"
    assert len(ok(api.get(path + "/history"))) == 2
    configure(api)
    monkeypatch.setattr(pi, "run", lambda *a: offer("10000", "JPY"))
    execute(api, job(api))
    row = ok(api.get("/v1/products/h100/references"))[2]
    assert row["reference_usd"] == "70.00" and row["reference_cny"] == "560.00"


def test_list_price_migrations_keep_edited_profiles_and_region_settings(api):
    from app.storage.db import ROOT

    profile = ok(api.get("/admin/agent-prompts/market"))
    assert "公开参考价" in profile["instruction"]
    with db() as conn:
        conn.execute("UPDATE agent_prompt SET instruction='自定义任务', version=1 WHERE kind='market'")
        conn.execute(
            """UPDATE market_rule SET instruction='自定义区域指令', enabled=false,
               valid_hours=12, interval_minutes=90 WHERE region='EUROPE'"""
        )
        for name in ("008_market_list_prices.sql", "009_market_region_templates.sql"):
            conn.execute((ROOT / "migrations" / name).read_text(encoding="utf8"))
        row = conn.execute("SELECT * FROM market_rule WHERE region='EUROPE'").fetchone()
        assert row["instruction"] == "自定义区域指令" and row["version"] == 1
        assert not row["enabled"] and (row["valid_hours"], row["interval_minutes"]) == (12, 90)
    assert ok(api.get("/admin/agent-prompts/market"))["instruction"] == "自定义任务"


def test_profile_edits_and_isolated_drafts(api, monkeypatch):
    root = "/admin/agent-prompts"
    profiles = ok(api.get(root))["items"]
    assert {r["kind"] for r in profiles} == {"market", "news", "fx"}
    seen = []

    def model(skill, context):
        seen.append(context)
        if skill == "industry-news":
            return pi.Report({"items": [], "reason": "无新增"}, pages={URL: "page"})
        if skill == "fx-rate":
            return fixing()
        return offer("55")

    monkeypatch.setattr(pi, "run", model)
    configure(api)
    for kind in ("market", "fx", "news"):
        path = f"{root}/{kind}"
        version = ok(api.get(path))["version"]
        params = {"expected_version": version, "instruction": kind + " 改查询内容"}
        assert ok(api.patch(path, json=params))["version"] == version + 1
        assert api.patch(path, json=params).status_code == 409
        request = {"sku": "h100", "region": "EUROPE"} if kind == "market" else {}
        url = f"/admin/{kind}-runs"
        assert api.post(url, json={**request, "prompt_override": "draft"}).status_code == 422
        ids = []
        for draft in ("临时一", "临时二", None):
            ids.append(
                ok(api.post(url, json={**request, "preview": True, "prompt_override": draft}))["job_id"]
            )
        assert len(set(ids)) == 3
        for i in ids:
            batch = worker.claim_batch()
            assert len(batch) == 1 and str(batch[0]["id"]) == i
            worker.process_batch(batch)
            task = ok(api.get("/admin/runs/" + i))
            assert task["state"] == "done" and task["prompt_version"] == version + 1
        assert [c["task_instruction"] for c in seen[-3:]] == ["临时一", "临时二", params["instruction"]]
        assert ok(api.get(path))["instruction"] == params["instruction"]
    assert seen[0]["instruction"] == "第1次规则" and seen[-1]["source"] == "行业公开动态"
    with db() as conn:
        assert not conn.execute("SELECT * FROM observation").fetchall()


def test_new_profile_rejects_in_flight_results(api):
    ident = submit(api)
    running = worker.claim()
    prepared = worker.prepare(running)
    ok(api.patch("/admin/agent-prompts/fx", json={"instruction": "另一要求", "expected_version": 1}))
    worker.finish(running, prepared, {"status": "quoted"}, 0)
    assert ok(api.get("/admin/runs/" + ident))["state"] == "cancelled"
    assert not ok(api.get(f"/admin/fx/{today()}"))["rate"]


def test_krw_conversion_does_not_round_intermediate_rate(api, monkeypatch):
    raw = fixing()
    raw.payload["rates"] = [
        {"base": "USD", "quote": "CNY", "value": "6.7083"},
        {"base": "CNY", "quote": "KRW", "value": "199.97"},
    ]
    raw.pages[URL] = "USD/CNY 6.7083 CNY/KRW 199.97"
    monkeypatch.setattr(pi, "run", lambda *args: raw)
    assert execute(api, submit(api))["result"]["applied"] == "updated"
    configure(api)
    monkeypatch.setattr(pi, "run", lambda *args: offer("57109900", "KRW"))
    execute(api, job(api))
    row = ok(api.get("/v1/products/h100/references"))[2]
    assert (row["reference_usd"], row["reference_cny"]) == ("42572.98", "285592.34")


def test_schedule_stale_data_and_recovery(api, monkeypatch):
    path = "/admin/fx-schedule"
    data = ok(api.patch(path, json={"enabled": False, "expected_version": 1, "at_local": "09:45"}))
    assert data["due"] is None and data["at_local"] == "09:45:00"
    assert api.patch(path, json={"expected_version": 1}).status_code == 409
    worker.tick()
    assert all(t["kind"] != "fx" for t in ok(api.get("/admin/runs"))["items"])
    with db() as conn:
        conn.execute("UPDATE run SET state='cancelled'")
    data = ok(
        api.patch(
            path, json={"enabled": True, "expected_version": 2, "retry_minutes": 10, "max_retries": 1}
        )
    )
    assert data["due"] and data["version"] == 3
    with db() as conn:
        conn.execute("UPDATE fx_schedule SET due=now()")
    worker.tick()
    worker.tick()
    row = worker.claim()
    assert row["kind"] == "fx" and not worker.claim()
    stale = fixing()
    stale.payload["source_day"] = str(today() - timedelta(days=1))
    monkeypatch.setattr(pi, "run", lambda *a: stale)
    worker.process_one(row)
    task = ok(api.get("/admin/runs/" + str(row["id"])))
    assert task["state"] == "failed" and task["result"]["reason"] == "source_day_mismatch"
    assert ok(api.get(path))["misses"] == 1
    assert not ok(api.get(f"/admin/fx/{today()}"))["rate"]
    monkeypatch.setattr(pi, "run", lambda *a: fixing())
    ident = ok(api.post(f"/admin/runs/{row['id']}/retry"))["job_id"]
    assert execute(api, ident)["state"] == "done"
    assert ok(api.get(path))["misses"] == 0
    assert ok(api.get(path))["last_day"] == str(today())


def test_codemode_receipts_and_search_configuration(monkeypatch, tmp_path):
    for key in runtime.MODEL_KEYS:
        monkeypatch.setenv("PI_" + key, "example")
    monkeypatch.setenv("BRAVE_API_KEY", "configured")
    _, env = runtime.environment(tmp_path)
    assert (
        "brave" in (tmp_path / "web-search.json").read_text() and env["BRAVE_API_KEY"] == "configured"
    )
    assert "codemode" in pi.WEB_TOOLS and "bash" not in pi.WEB_TOOLS
    report = pi.Report({})
    receipts.receipt(
        report,
        {
            "toolName": "fetch_content",
            "parentToolCallId": "nested",
            "result": {"structuredContent": {"urls": [{"url": URL, "content": "USD 123"}]}},
        },
        {"urls": [URL]},
    )
    report.verify(URL, "USD 123")
    assert report.calls[0]["nested"]
    monkeypatch.setattr(
        pi, "run", lambda *a: pi.Report({"items": []}, calls=[{"tool": "codemode", "error": False}])
    )
    with pytest.raises(pi.ResearchError, match="research_unavailable"):
        news_agent.collect({})


def test_correction_reuses_the_right_pages_only():
    import json

    events = [
        {
            "type": "tool_execution_end",
            "toolName": "get_search_content",
            "toolCallId": "a",
            "result": {
                "details": {"url": URL, "contentLength": 125},
                "content": [{"type": "text", "text": "# title\n\noriginal passage"}],
            },
        },
        {
            "type": "message_end",
            "message": {"role": "assistant", "content": [{"type": "text", "text": "{"}]},
        },
    ]
    answer = json.dumps(
        {
            "type": "message_end",
            "message": {"role": "assistant", "content": [{"type": "text", "text": "{}"}]},
        }
    ).encode()
    with pi.session():
        with pytest.raises(pi.ResearchError, match="invalid_agent_response"):
            pi.decode(b"\n".join(json.dumps(e).encode() for e in events), 100)
        pi.decode(answer, 50).verify(URL, "original passage")
    with pi.session():
        assert not pi.decode(answer, 50).pages


def test_fx_receipt_must_match_the_full_number(monkeypatch):
    raw = fixing()
    raw.pages[URL] = "USD 700 JPY 4.200 KRW 200 EUR 1.10"
    monkeypatch.setattr(pi, "run", lambda *args: raw)
    assert rates.collect({"day": str(today())})[0].status == "quoted"
    for wrong in ("1700.00", "700.001"):
        raw.pages[URL] = f"USD {wrong} JPY 4.20 KRW 200 EUR 1.1"
        with pytest.raises(pi.ResearchError, match="original_evidence_missing"):
            rates.collect({"day": str(today())})


def test_technical_cross_rate_failure_can_be_retried_after_cooldown(api, monkeypatch):
    day = str(today())
    ok(api.put("/admin/fx/" + day, json={"rate": "7", "expected_version": 0}))
    configure(api)
    monkeypatch.setattr(pi, "run", lambda *a: offer("1200", "INR"))
    assert execute(api, job(api))["state"] == "done"
    with db() as conn:
        conn.execute("UPDATE fx_schedule SET retry_minutes=5,max_retries=1")
        scheduling.ensure_market_rates(conn)
    run = worker.claim()
    assert run["target"] == day + "/INR"
    with db() as conn:
        conn.execute("UPDATE run SET state='failed',finished=now() WHERE id=%s", (run["id"],))
        scheduling.ensure_market_rates(conn)
    assert not worker.claim()
    with db() as conn:
        conn.execute("UPDATE run SET finished=now()-interval '6 minutes' WHERE id=%s", (run["id"],))
        scheduling.ensure_market_rates(conn)
        scheduling.ensure_market_rates(conn)
    second = worker.claim()
    assert second and not worker.claim()
    with db() as conn:
        conn.execute(
            "UPDATE run SET state='failed',finished=now()-interval '6 minutes' WHERE id=%s",
            (second["id"],),
        )
        scheduling.ensure_market_rates(conn)
    assert not worker.claim()


def test_price_with_noncontiguous_model_description():
    raw = offer("4699.00")
    raw.payload["quote"]["evidence"] = "$4,699.00 ... new in stock"
    raw.pages[URL] = "Product page $4,699.00\ncondition new\nin stock"
    report = market.price_result(raw.payload, raw, "NORTH_AMERICA")
    assert report.quote.evidence == "4,699.00"
    raw.pages[URL] = "Another product $14,699.00"
    with pytest.raises(pi.ResearchError, match="original_evidence_missing"):
        market.price_result(raw.payload, raw, "NORTH_AMERICA")


def test_news_missing_source_does_not_hide_other_articles(monkeypatch):
    item = {
        "title": "Title",
        "source_name": "Publisher",
        "url": URL,
        "summary": "一",
        "body": "二",
        "evidence": "A B",
        "publish": False,
    }
    data = pi.Report(
        {"items": [item, {**item, "url": "https://other.example/"}]}, pages={URL: "A and B"}
    )
    monkeypatch.setattr(pi, "run", lambda *args: data)
    bulletin, _ = news_agent.collect({})
    assert len(bulletin.items) == 1 and bulletin.items[0].source_note == "A B"
    assert bulletin.items[0].evidence is None
    assert bulletin.omitted == [{"index": 1, "reason": "original_evidence_missing"}]


def test_source_check_accepts_only_passages_read_on_the_original_page():
    report = pi.Report({})
    artifact = {
        "sources": [{"url": URL, "fetched": True}],
        "passages": [
            {"source_url": URL, "text": "provider summary"},
            {"source_url": URL, "extraction_span": {"start": 5, "end": 12}, "text": "article"},
        ],
    }
    receipts.receipt(
        report, {"toolName": "source_check", "result": {"details": {"artifact": artifact}}}, {}
    )
    assert report.pages == {URL: "article"}
    assert report.calls[0]["read_urls"] == [URL]


def test_web_transport_settings(monkeypatch, tmp_path):
    import json

    for key in runtime.MODEL_KEYS:
        monkeypatch.setenv("PI_" + key, "example")
    monkeypatch.setenv("PI_WEB_PROXY", "http://127.0.0.1:1234")
    monkeypatch.delenv("PI_REMOTE_READER", raising=False)
    _, env = runtime.environment(tmp_path)
    config = json.loads((tmp_path / "web-search.json").read_text())
    assert config["proxy"] == "http://127.0.0.1:1234" and config["lockProxy"]
    assert "PI_WEB_PROXY" not in env
    assert config["fetchRouting"]["providers"] == ["http"]
    monkeypatch.setenv("PI_WEB_PROXY", "direct")
    monkeypatch.setenv("PI_REMOTE_READER", "1")
    runtime.environment(tmp_path)
    config = json.loads((tmp_path / "web-search.json").read_text())
    assert "proxy" not in config
    assert config["fetchRouting"]["providers"] == ["http", "jina"]


def test_native_result_does_not_depend_on_final_chat_text():
    import json

    payload = {"items": [{"body": '正文包含换行\n和引号"'}]}
    events = [
        {
            "type": "tool_execution_start",
            "toolName": "submit_result",
            "toolCallId": "1",
            "args": payload,
        },
        {
            "type": "tool_execution_end",
            "toolName": "submit_result",
            "toolCallId": "1",
            "result": {"details": {"submitted": True}},
        },
        {
            "type": "message_end",
            "message": {"role": "assistant", "content": [{"type": "text", "text": "已提交"}]},
        },
    ]

    def decode():
        return pi.decode(b"\n".join(json.dumps(e).encode() for e in events), 100)

    assert decode().payload == payload and not decode().calls
    events[1]["isError"] = True
    with pytest.raises(pi.ResearchError, match="invalid_agent_response"):
        decode()
    events.pop(1)
    with pytest.raises(pi.ResearchError, match="invalid_agent_response"):
        decode()
