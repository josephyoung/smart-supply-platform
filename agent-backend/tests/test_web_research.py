"""Plugin receipts and PostgreSQL worker integration. Live services are not required."""

import json

import pytest
from test_jobs import RULE, URL, offer, ok

from app.agents import events as receipts
from app.agents import market, pi, rates, runtime
from app.jobs import scheduling, worker
from app.storage.db import db

# Four records supplied by the test database migration.
AREAS = ("CN_MAINLAND", "NORTH_AMERICA", "EUROPE", "APAC_EX_CN")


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
    receipts.receipt(raw, event, {"query": "GPU", "token": "ignored"})
    assert raw.calls[0]["error"] and raw.calls[0]["arguments"] == {"query": "GPU"}
    monkeypatch.setattr(pi, "run", lambda *args: raw)
    with pytest.raises(pi.ResearchError, match="search_rate_limited"):
        market.collect({})
    event["result"]["structuredContent"]["queries"] = [
        {"provider": "keenable", "results": [{"url": URL}]}
    ]
    raw.calls.clear()
    receipts.receipt(raw, event, {})
    assert raw.calls[0]["providers"] == ["keenable"] and not raw.pages
    raw.payload = offer("123").payload
    with pytest.raises(pi.ResearchError, match="original_evidence_missing"):
        market.collect({})


def test_pi_owns_price_units_and_currency():
    raw = offer("115000", "CNY")
    raw.pages[URL] = "供货商 ¥11.5万 1-9 台，¥11万 10 台起"
    raw.payload["quote"].update(evidence="¥11.5万", unit="台")
    report = market.price_result(raw.payload, raw, "CN_MAINLAND")
    assert report.quote.amount == 115000
    raw.payload["quote"]["url"] = "https://different.example/"
    with pytest.raises(pi.ResearchError, match="original_evidence_missing"):
        market.price_result(raw.payload, raw, "CN_MAINLAND")


def test_empty_or_malformed_candidate_notes_do_not_hide_price():
    raw = offer("123")
    raw.payload["quote"]["evidence"] = 123
    raw.payload["candidates"] = [
        {"url": URL, "reason": "另一种规格"},
        "unstructured note",
        {"url": "https://not-read.example", "reason": "not opened"},
    ]
    result = market.price_result(raw.payload, raw, "EUROPE")
    assert result.quote.amount == 123 and result.quote.evidence == "123"
    assert [n.url for n in result.candidates] == [URL]
    raw.payload["region_id"] = "NORTH_AMERICA"
    with pytest.raises(pi.ResearchError, match="invalid_region_response"):
        market.price_result(raw.payload, raw, "EUROPE")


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
    assert set(context["product"]) == {"sku", "name", "specs", "series", "unit", "brand"}
    assert context["previous_links"] == [URL] and "previous_url" not in context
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
            assert context["region_id"] == "EUROPE" and URL not in context["previous_links"]
            assert "merchant.example" not in context["regional_sites"]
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
    for key in runtime.MODEL_KEYS:
        monkeypatch.setenv("PI_" + key, "placeholder")
    monkeypatch.setenv("SUPPLY_ADMIN_TOKEN", "never-copy-this")
    _, env = runtime.environment(tmp_path)
    assert "SUPPLY_ADMIN_TOKEN" not in env
    assert env["PI_CODING_AGENT_DIR"] == str(tmp_path)
    config = json.loads((tmp_path / "web-search.json").read_text())
    assert config["retrievalOnly"] and config["workflow"] == "none"
    assert len(config["searchRouting"]["providers"]) > 1
    assert not (tmp_path / "mcp.json").exists()


def test_plugin_routing_and_isolated_key(monkeypatch, tmp_path):
    for key in runtime.MODEL_KEYS:
        monkeypatch.setenv("PI_" + key, "inference-only")
    monkeypatch.delenv("PI_REMOTE_READER", raising=False)
    monkeypatch.delenv("PI_OPENAI_SEARCH_API_KEY", raising=False)
    _, env = runtime.environment(tmp_path, skill="gpu-reference-price")
    config = json.loads((tmp_path / "web-search.json").read_text())
    assert config["fetchRouting"]["providers"] == ["http", "parallel-mcp", "jina"]
    assert config["searchProvider"][-1] == "parallel-mcp"
    assert {"empty", "domain-miss"} <= set(config["searchRouting"]["fallbackOn"])
    assert "OPENAI_API_KEY" not in env and env["PI_WEB_ACCESS_RETRIEVAL_ONLY"] == "1"
    monkeypatch.setenv("PI_OPENAI_SEARCH_API_KEY", "search-only")
    monkeypatch.setenv("PI_REMOTE_READER", "0")
    _, env = runtime.environment(tmp_path, skill="gpu-reference-price")
    config = json.loads((tmp_path / "web-search.json").read_text())
    assert config["fetchRouting"]["providers"] == ["http"]
    assert env["OPENAI_API_KEY"] == "search-only" and env["SUPPLY_MODEL_KEY"] == "inference-only"
    assert "PI_WEB_ACCESS_RETRIEVAL_ONLY" not in env
    assert not config["retrievalOnly"] and config["searchRouting"]["providers"][0] == "openai"


def test_skill_fetch_routes_reload_and_preserve_operator_opt_out(monkeypatch, tmp_path):
    for key in runtime.MODEL_KEYS:
        monkeypatch.setenv("PI_" + key, "example")
    monkeypatch.delenv("PI_REMOTE_READER", raising=False)
    config = tmp_path / "web-search.json"
    runtime.environment(tmp_path, skill="fx-rate")
    assert json.loads(config.read_text())["fetchRouting"]["providers"] == ["http", "jina"]
    runtime.environment(tmp_path, skill="industry-news")
    news_config = json.loads(config.read_text())
    assert news_config["fetchRouting"]["providers"] == [
        "http",
        "parallel-mcp",
        "jina",
    ]
    runtime.environment(tmp_path, skill="news-editor")
    assert json.loads(config.read_text())["fetchRouting"]["providers"] == ["http"]
    monkeypatch.setattr(runtime, "SKILLS", tmp_path / "skills")
    profile = runtime.SKILLS / "new-source" / "web-search.json"
    profile.parent.mkdir(parents=True)
    import shutil

    shutil.copytree(runtime.ROOT / ".pi/skills/search", runtime.SKILLS / "search")
    for providers in (["http", "jina"], ["http", "parallel-mcp"]):
        profile.write_text(
            json.dumps({"fetchRouting": {"providers": providers, "allowRemoteHostedProviders": True}})
        )
        runtime.environment(tmp_path, skill="new-source")
        assert json.loads(config.read_text())["fetchRouting"]["providers"] == providers
    monkeypatch.setenv("PI_REMOTE_READER", "0")
    runtime.environment(tmp_path, skill="new-source")
    assert not json.loads(config.read_text())["fetchRouting"]["allowRemoteHostedProviders"]


def test_news_uses_plugin_fallback_without_fanning_out_every_query(monkeypatch, tmp_path):
    for name in (*runtime.REQUIRED.values(), *runtime.OPTIONAL, "PI_OPENAI_SEARCH_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    env = {}
    config = runtime.web_settings("industry-news", env)
    assert "searchProvider" not in config and "provider" not in config
    assert "SUPPLY_WEB_PROVIDERS" not in env
    routing = config["searchRouting"]
    assert routing["providers"][:3] == ["keenable", "parallel-mcp", "exa"]
    assert {"quota", "network", "empty", "domain-miss"} <= set(routing["fallbackOn"])
    monkeypatch.setenv("BRAVE_API_KEY", "test-only")
    assert runtime.web_settings("industry-news", {})["searchRouting"]["providers"][0] == "brave"
    for skill in ("fx-rate", "gpu-reference-price"):
        assert "exa" in runtime.web_settings(skill, {})["searchProvider"]


def test_automatic_search_keeps_partial_quota_receipt_without_exposing_error_body():
    report = pi.Report({})
    data = {
        "queries": [
            {"provider": "primary", "results": [{"url": URL}]},
            {"error": "HTTP 429 quota exceeded. Private diagnostic."},
        ]
    }
    receipts.receipt(report, {"toolName": "web_search", "result": {"structuredContent": data}}, {})
    call = report.calls[0]
    assert call["partial_error_codes"] == ["search_rate_limited"]
    assert not call["error"] and call["result_count"] == 1
    assert "Private diagnostic" not in str(call)


def test_search_channels_and_partial_failure_are_reported(monkeypatch, tmp_path):
    for key in runtime.MODEL_KEYS:
        monkeypatch.setenv("PI_" + key, "inference-only")
    for name in ["BOCHA", "BAIZHI", "ZAI"]:
        monkeypatch.setenv(name + "_API_KEY", "search-only")
    _, env = runtime.environment(tmp_path, skill="gpu-reference-price")
    configured = json.loads((tmp_path / "web-search.json").read_text())["searchProvider"]
    assert {"bocha", "baizhi", "zai"} <= set(configured)
    assert json.loads(env["SUPPLY_WEB_PROVIDERS"]) == configured
    assert env["BOCHA_API_KEY"] == "search-only"
    assert "BOCHA_API_KEY" not in (tmp_path / "web-search.json").read_text()
    report = pi.Report({})
    data = {
        "queries": [
            {"provider": "keenable", "results": [{"url": URL}]},
            {"provider": "exa", "error": "unavailable"},
        ],
        "unreturnedProviders": ["exa"],
    }
    receipts.receipt(report, {"toolName": "web_search", "result": {"structuredContent": data}}, {})
    assert report.calls[0]["providers"] == ["keenable"]
    assert report.calls[0]["unreturned_providers"] == ["exa"]
    assert not report.calls[0]["error"]


def test_regional_discovery_shares_sites_without_crossing_markets_or_copying_offers(api, monkeypatch):
    enable(api)
    monkeypatch.setattr(pi, "run", lambda *args: offer("999.99"))
    ok(api.post("/admin/market-runs", json={"sku": "l4", "region": "CN_MAINLAND"}))
    assert worker.once()
    for region in ("CN_MAINLAND", "EUROPE"):
        ok(api.post("/admin/market-runs", json={"sku": "h100", "region": region}))
    jobs = worker.claim_batch()
    assert len(jobs) == 2
    for job in jobs:
        context = worker.prepare(job)[2]
        sites = ["merchant.example"] if job["target"] == "CN_MAINLAND" else []
        assert context["regional_sites"] == sites
        assert context["previous_links"] == [] and "source_urls" not in context
        assert URL not in str(context) and "999.99" not in str(context)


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
    results = market.regional_results(
        raw, {"product": {"sku": "new-model"}, "regions": [{"region_id": r} for r in AREAS]}
    )
    assert results["CN_MAINLAND"].reason == "b" and results["EUROPE"].reason == "c"
    assert isinstance(results["APAC_EX_CN"], pi.ResearchError)


def test_batch_context_passes_only_task_links_without_crossing_regions(monkeypatch):
    product = {"sku": "new", "name": "new GPU"}
    rows = [
        {"region_id": "EUROPE", "source_urls": [URL, URL + "-2"], "previous_links": ["unread"]},
        {"region_id": "APAC_EX_CN", "source_urls": []},
    ]

    def inspect(skill, context, timeout=None):
        if timeout:
            assert context["response_keys"]["expected"] == ["APAC_EX_CN"]
        assert context["regions"] == rows
        raw = offer("200")
        raw.payload = {"sku": product["sku"], "regions": [{**raw.payload, "region_id": "EUROPE"}]}
        return raw

    monkeypatch.setattr(pi, "run", inspect)
    results, _ = market.price_batch([{"product": product, **r} for r in rows])
    assert results["EUROPE"].quote.amount == 200
    assert isinstance(results["APAC_EX_CN"], pi.ResearchError)


def test_sold_out_listing_is_researched_again_and_displayed_in_both_apis(api, monkeypatch):
    from app.storage.db import today

    enable(api)
    day = f"/admin/fx/{today()}"
    ok(api.put(day, json={"rate": "7", "expected_version": 0}))
    ok(api.put(day + "/cross/GBP", json={"usd_per_unit": "1.25", "source": "test"}))
    route = "/products/b200/references"
    job = {"sku": "b200", "region": "EUROPE"}
    listing = offer("35219.40", "GBP")
    listing.pages[URL] = "B200 SXM 180GB £35,219.40 Sold out"
    quote = listing.payload["quote"]
    quote.update(
        evidence="35,219.40",
        availability="Sold out",
        unit="module",
        tax_shipping="VAT included",
        source_role="商家官网",
    )
    old = pi.Report(
        {"status": "missing", "reason": "旧规则", "sample": {**quote, "basis": "只查现货"}},
        pages=listing.pages,
    )
    monkeypatch.setattr(pi, "run", lambda *args: old)
    ok(api.post("/admin/market-runs", json=job))
    assert worker.once()
    assert ok(api.get("/v1" + route))[2]["reference_usd"] is None

    def revisit(skill, context):
        assert context["previous_links"] == [URL] and "source_urls" not in context
        assert "35219" not in str(context) and "Sold out" not in str(context)
        assert context["instruction"] == "查公开标价"
        return listing

    ok(
        api.patch(
            RULE, json={"changes": {"EUROPE": {"expected_version": 2, "instruction": "查公开标价"}}}
        )
    )
    monkeypatch.setattr(pi, "run", revisit)
    ok(api.post("/admin/market-runs", json=job))
    assert worker.once()
    for prefix in ("/admin", "/v1"):
        row = ok(api.get(prefix + route))[2]
        assert row["status"] == "fresh" and row["source_url"] == URL
        assert row["source_role"] == "商家官网"
        assert (row["original_amount"], row["original_currency"]) == ("35219.40", "GBP")
        assert (row["reference_usd"], row["reference_cny"]) == ("44024.25", "308169.75")
        assert (row["availability"], row["unit"], row["tax_shipping"]) == (
            "Sold out",
            "module",
            "VAT included",
        )
        assert row["source_quoted_at"] is None
    manual = {"changes": {"EUROPE": {"expected_version": 0, "value": "123"}}}
    ok(api.patch("/admin" + route, json=manual))
    row = ok(api.get("/v1" + route))[2]
    assert row["status"] == "manual" and row["reference_usd"] == "123.00"
    assert row["availability"] is row["source_url"] is row["tax_shipping"] is row["unit"] is None
    assert row["source_role"] is None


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
    assert not market.verified_sample({**sample, "evidence_max": "55"}, raw)


def test_partial_web_receipts_are_not_silent_or_mistaken_for_price_evidence():
    raw = pi.Report({})
    receipts.receipt(
        raw,
        {
            "toolName": "web_search",
            "result": {
                "details": {"truncated": True},
                "structuredContent": {
                    "queries": [
                        {
                            "provider": "all",
                            "providers": ["keenable", "parallel-mcp"],
                            "results": [{"url": URL, "snippet": "USD 123"}],
                        }
                    ]
                },
            },
        },
        {"query": "GPU"},
    )
    assert raw.calls[0]["providers"] == ["keenable", "parallel-mcp"]
    assert raw.calls[0]["truncated"] and not raw.pages
    other = URL + "/other"
    receipts.receipt(
        raw,
        {
            "toolName": "fetch_content",
            "result": {
                "structuredContent": {
                    "urls": [
                        {"url": URL, "error": "unable to read"},
                        {"url": other, "content": "USD 123"},
                    ]
                },
            },
        },
        {"urls": [URL, other]},
    )
    assert raw.unread_urls() == [URL] and not raw.contains(URL, "123")
    assert "unable to read" not in str(raw.calls)
    raw.record(URL, "USD 140")
    assert not raw.unread_urls() and raw.contains(URL, "140")


def test_partial_batch_retries_only_empty_rows_and_preserves_verified_prices(api, monkeypatch):
    enable(api)
    for target in ["NORTH_AMERICA", "EUROPE"]:
        ok(api.post("/admin/market-runs", json={"sku": "l4", "region": target}))
    jobs = worker.claim_batch()
    assert len(jobs) == 2
    failed_url = "https://unread.example/item"
    raw = offer("123")
    raw.calls = [
        {"tool": "fetch_content", "error": False, "read_urls": [URL], "failed_urls": [failed_url]}
    ]
    raw.payload = {
        "sku": "l4",
        "regions": [
            {**raw.payload, "region_id": "NORTH_AMERICA"},
            {
                "region_id": "EUROPE",
                "status": "missing",
                "reason": "商家页面没有读完",
                "request_followup": True,
            },
        ],
    }
    monkeypatch.setattr(pi, "run", lambda *args: raw)
    worker.process_batch(jobs)
    only = worker.claim_batch()
    assert len(only) == 1 and only[0]["target"] == "EUROPE"
    context = worker.prepare(only[0])[2]
    assert context["previous_links"] == []  # Neither shared receipt was assigned to Europe.
    assert context["retry_reason"] == "single_region_review"
    assert "123" not in str(context["previous_links"])
    assert ok(api.get("/admin/products/l4/references"))[1]["reference_usd"] == "123.00"
    monkeypatch.setattr(pi, "run", lambda *args: offer("141"))
    worker.process_batch(only)
    assert not worker.claim_batch()
    completed = task(api, only[0])
    assert completed["attempts"] == 2 and completed["result"]["status"] == "quoted"
    assert completed["result"]["prior_attempt"]["unread_urls"] == [failed_url]
    assert ok(api.get("/admin/products/l4/references"))[2]["reference_usd"] == "141.00"


def test_pi_can_request_one_isolated_search_for_an_unfinished_market():
    job = {"kind": "market", "attempts": 1}
    result = {"batch_size": 4, "status": "missing", "calls": [{"tool": "web_search"}]}
    assert not worker.needs_market_followup(job, result, False)
    result["request_followup"] = True
    assert worker.needs_market_followup(job, result, False)
    assert not worker.needs_market_followup({**job, "attempts": 2}, result, False)
    assert not worker.needs_market_followup(job, {**result, "status": "quoted"}, False)
    assert worker.needs_market_followup(job, {**result, "batch_size": 1}, False)
    assert not worker.needs_market_followup(
        job, {**result, "batch_size": 1, "request_followup": False}, False
    )


def test_verified_absence_is_not_a_failure_and_can_be_researched_again(api, monkeypatch):
    enable(api)
    ident = ok(api.post("/admin/market-runs", json={"sku": "l4", "region": "EUROPE"}))["job_id"]
    raw = pi.Report({"status": "missing", "reason": "售罄"}, pages={URL: "sold out"})
    monkeypatch.setattr(pi, "run", lambda *args: raw)
    assert worker.once() and not worker.claim_batch()
    row = ok(api.get("/admin/products/l4/references"))[2]
    assert row["status"] == "missing" and row["collected_at"] and not row["reference_usd"]
    public = ok(api.get("/v1/products/l4/references"))[2]
    assert public["collected_at"] == row["collected_at"]
    assert public["source_quoted_at"] is None and public["reference_usd"] is None
    assert "evidence" not in public and "failure" not in public
    retry = ok(api.post(f"/admin/runs/{ident}/retry"))["job_id"]
    assert retry != ident
    monkeypatch.setattr(pi, "run", lambda *args: offer("145"))
    assert worker.once()
    assert api.post(f"/admin/runs/{retry}/retry").status_code == 409
    assert ok(api.get("/admin/products/l4/references"))[2]["reference_usd"] == "145.00"


def test_missing_currency_requests_official_equation_only_once(api, monkeypatch):
    from app.storage.db import today

    enable(api)
    day = str(today())
    ok(api.put("/admin/fx/" + day, json={"rate": "7", "expected_version": 0}))
    old_schedule = ok(api.get("/admin/fx-schedule"))
    monkeypatch.setattr(pi, "run", lambda *args: offer("100000", "INR"))
    for target in ("EUROPE", "APAC_EX_CN"):
        ok(api.post("/admin/market-runs", json={"sku": "l4", "region": target}))
        assert worker.once()
    with db() as conn:
        scheduling.ensure_market_rates(conn)
        scheduling.ensure_market_rates(conn)
    job = worker.claim()
    assert job["target"] == day + "/INR" and not worker.claim()

    def rate(skill, context):
        assert skill == "fx-rate" and context["day"] == day and context["cross_currency"] == "INR"
        return pi.Report(
            {
                "status": "quoted",
                "url": URL,
                "reason": "bank",
                "source_day": day,
                "rates": [{"base": "INR", "quote": "CNY", "units": "100", "value": "7.2613"}],
            },
            pages={URL: f"{day} 100 INR = 7.2613 CNY"},
        )

    monkeypatch.setattr(pi, "run", rate)
    worker.process_one(job)
    assert task(api, job)["result"]["applied_crosses"] == ["INR"]
    assert ok(api.get("/admin/fx/" + day))["version"] == 1
    assert ok(api.get("/admin/fx-schedule")) == old_schedule
    for row in ok(api.get("/v1/products/l4/references"))[2:]:
        assert (row["reference_usd"], row["reference_cny"]) == ("1037.33", "7261.30")
        assert row["cross_rate"]["source"] == URL
    with db() as conn:
        scheduling.ensure_market_rates(conn)
    assert not worker.claim()


def test_cross_lookup_does_not_replace_manual_rate_or_accept_wrong_pair(api, monkeypatch):
    from app.jobs.scheduling import schedule
    from app.storage.db import today

    day = str(today())
    ok(api.put(f"/admin/fx/{day}", json={"rate": "7", "expected_version": 0}))
    with db() as conn:
        schedule(conn, "fx", target=day + "/XYZ")
    job = worker.claim()
    ok(api.put(f"/admin/fx/{day}/cross/XYZ", json={"source": "manual", "usd_per_unit": "0.07"}))
    raw = pi.Report(
        {
            "status": "quoted",
            "url": URL,
            "source_day": day,
            "reason": "official",
            "rates": [{"base": "USD", "quote": "XYZ", "value": "80"}],
        },
        pages={URL: f"{day} 1 USD = 80 XYZ"},
    )
    monkeypatch.setattr(pi, "run", lambda *args: raw)
    worker.process_one(job)
    assert task(api, job)["result"]["applied_crosses"] == []
    with db() as conn:
        value = conn.execute("select origin from cross_rate where currency='XYZ'").fetchone()
        assert value["origin"] == "manual"
    with pytest.raises(pi.ResearchError, match="missing_cross_rate"):
        rates.collect({"day": day, "cross_currency": "ABC"})


def test_market_collection_never_bypasses_disabled_dollar_timer(api):
    enable(api)
    with db() as conn:
        conn.execute("UPDATE market_rule SET due=now()+interval '1 day'")
        conn.execute("UPDATE fx_schedule SET enabled=false, due=NULL")
    ok(api.post("/admin/market-runs", json={"sku": "l4", "preview": True}))
    worker.tick()
    with db() as conn:
        assert not conn.execute("SELECT 1 FROM run WHERE kind='fx'").fetchone()
    # A real collection still saves original prices without creating an FX task.
    ok(api.post("/admin/market-runs", json={"sku": "l4"}))
    worker.tick()
    worker.tick()
    with db() as conn:
        assert conn.execute("SELECT 1 FROM run WHERE kind='market' AND NOT preview").fetchone()
        assert not conn.execute("SELECT 1 FROM run WHERE kind='fx'").fetchone()
        assert not conn.execute("SELECT enabled FROM fx_schedule").fetchone()["enabled"]


def test_manual_rates_only_run_pi_for_a_new_uncovered_currency(api, monkeypatch):
    from app.storage.db import today

    enable(api)
    day = f"/admin/fx/{today()}"
    ok(api.put(day, json={"rate": "7", "expected_version": 0}))
    ok(api.put(day + "/cross/EUR", json={"usd_per_unit": "1.2", "source": "manual"}))
    for currency in ("USD", "CNY", "EUR", "GBP"):
        monkeypatch.setattr(pi, "run", lambda *args, currency=currency: offer("100", currency))
        ok(api.post("/admin/market-runs", json={"sku": "l4", "region": "EUROPE"}))
        jobs = worker.claim_batch()
        assert jobs[0]["kind"] == "market"
        worker.process_on_demand(jobs)
        assert task(api, jobs[0])["state"] == "done"
        if currency != "GBP":
            assert not worker.claim()
    requested = worker.claim()
    assert requested["kind"] == "fx" and requested["target"] == f"{today()}/GBP"
    assert not worker.claim()
    assert ok(api.get(day))["version"] == 1
