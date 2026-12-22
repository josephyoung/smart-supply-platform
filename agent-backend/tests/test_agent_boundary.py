"""Offline role boundaries. The database is isolated and the model is synthetic."""

import json
from uuid import uuid4

import pytest
from test_jobs import PRICES, RULE, URL, configure, execute, job, offer, ok

from app.agents import pi, runtime, usage
from app.domain import fx
from app.jobs import scheduling, worker
from app.storage.db import db, today


def test_region_lifecycle_and_expiry_use_the_real_customer_and_owner_contracts(api, monkeypatch):
    area = "extra-42"
    created = ok(api.post(RULE, json={"region": area, "label": "新增市场", "sort": 5}))
    assert not created["enabled"] and not created["configured"]
    assert api.post(RULE, json={"region": area, "label": "重复"}).status_code == 409
    assert api.post("/admin/market-runs", json={"region": area}).status_code == 409
    request = {"sku": "h100", "region": area}
    changes = {area: {"expected_version": 1, "instruction": "目标条件", "enabled": True}}
    changed = ok(api.patch(RULE, json={"changes": changes}))["items"]
    assert changed[0]["region"] == area and len(changed) == 5
    assert api.patch(RULE, json={"changes": changes}).status_code == 409
    ok(api.put(f"/admin/fx/{today()}", json={"rate": "7.2500", "expected_version": 0}))

    def collect(skill, context):
        assert context["region"] == "新增市场" and context["instruction"] == "目标条件"
        return offer("20")

    monkeypatch.setattr(pi, "run", collect)
    monkeypatch.setattr(
        pi, "review", lambda *_: pytest.fail("final price must not trigger a second call")
    )
    execute(api, job(api, request))
    public = "/v1/products/h100/references"

    def current():
        return ok(api.get(public, params={"region": area}))[0]

    assert current()["reference_cny"] == "145.00"
    timing = {area: {"expected_version": 2, "interval_minutes": 300}}
    ok(api.patch(RULE, json={"changes": timing}))
    assert current()["status"] == "fresh"
    with db() as conn:
        conn.execute(
            "UPDATE observation SET expires=now()-interval '1 minute' WHERE region=%s", (area,)
        )
    owner = ok(api.get(PRICES))[0]
    assert (
        owner["status"] == "expired"
        and owner["reference_usd"] == "20.00"
        and owner["source_url"] == URL
    )
    stale = current()
    assert stale["status"] == "expired" and stale["needs_refresh"]
    assert stale["reference_usd"] == "20.00" and stale["reference_cny"] == "145.00"
    assert stale["last_verified"] == owner["last_verified"]
    for key, value in stale["last_verified"].items():
        assert stale[key] == owner[key] == value
    detail = ok(api.get("/v1/products/h100"))
    card = next(row for row in ok(api.get("/v1/products"))["items"] if row["sku"] == "h100")
    assert detail["references"][0] == stale
    for item in (detail, card):
        assert item["reference_count"] == 1 and item["global_reference_min_usd"] == "20.00"
        assert item["global_reference_min_needs_refresh"]
        assert item["global_reference_min_collected_at"] == stale["collected_at"]
    pending = job(api, request)
    assert current()["reference_usd"] == "20.00" and current()["refresh_status"] == "queued"
    assert api.delete(f"{RULE}/{area}?expected_version=2").status_code == 409
    assert ok(api.delete(f"{RULE}/{area}?expected_version=3"))["archived"]
    assert ok(api.get("/admin/runs/" + pending))["state"] == "cancelled"
    assert len(ok(api.get(public))) == 4
    assert api.get(public, params={"region": area}).status_code == 404
    assert (
        api.patch(PRICES, json={"changes": {area: {"value": "5", "expected_version": 0}}}).status_code
        == 404
    )
    assert ok(api.get(f"{PRICES}/{area}/history"))[0]["state"] == "quoted"
    assert ok(api.get(RULE, params={"include_archived": True}))["items"][0]["archived"]
    restored = ok(api.patch(RULE, json={"changes": {area: {"expected_version": 4, "archived": False}}}))
    assert not restored["items"][0]["enabled"]
    assert current()["status"] == "unconfigured"


def test_paused_failed_and_cleared_prices_keep_separate_lifecycles(api, monkeypatch):
    configure(api)
    path = "/v1/products/h100/references"
    fx = f"/admin/fx/{today()}"
    ok(api.put(fx, json={"rate": "7.00", "expected_version": 0}))

    def current():
        return ok(api.get(path, params={"region": "EUROPE"}))[0]

    def change(version, mode, **extra):
        data = {"expected_version": version, "mode": mode, **extra}
        ok(api.patch(PRICES, json={"changes": {"EUROPE": data}}))
        return current()

    def fail(*args):
        raise pi.ResearchError("agent_timeout")

    monkeypatch.setattr(pi, "run", fail)
    assert execute(api, job(api))["state"] == "failed"
    first = current()
    assert first["status"] == "failed" and not first["reference_usd"] and not first["last_verified"]
    monkeypatch.setattr(pi, "run", lambda *_: offer("125"))
    execute(api, job(api))
    original = current()
    assert original["status"] == "fresh" and not original["needs_refresh"]
    ok(api.patch(RULE, json={"changes": {"EUROPE": {"expected_version": 2, "enabled": False}}}))
    assert current()["reference_usd"] == "125.00"
    with db() as conn:
        conn.execute("UPDATE observation SET expires=now()-interval '1 hour'")
    ok(api.put(fx, json={"rate": "7.20", "expected_version": 1}))
    paused = current()
    assert paused["status"] == "expired" and paused["needs_refresh"]
    assert paused["reference_usd"] == "125.00" and paused["reference_cny"] == "900.00"
    assert paused["last_verified"]["reference_cny"] == paused["reference_cny"]
    assert paused["collected_at"] == original["collected_at"]
    assert ok(api.get(PRICES))[2]["reference_cny"] == "900.00"
    ok(api.patch(RULE, json={"changes": {"EUROPE": {"expected_version": 3, "enabled": True}}}))
    monkeypatch.setattr(pi, "run", fail)
    pending = job(api)
    claimed = worker.claim()
    assert current()["refresh_status"] == "running" and current()["reference_usd"] == "125.00"
    worker.process_one(claimed)
    assert ok(api.get("/admin/runs/" + pending))["state"] == "failed"
    failed = current()
    assert failed["status"] == "expired" and failed["refresh_status"] == "failed"
    assert failed["last_verified"] == paused["last_verified"]
    monkeypatch.setattr(pi, "run", lambda *_: offer("150"))
    execute(api, job(api))
    updated = current()
    assert updated["reference_usd"] == "150.00" and updated["status"] == "fresh"
    assert (
        not updated["needs_refresh"] and not updated["last_verified"] and not updated["refresh_status"]
    )
    assert change(0, "manual", value="175")["reference_usd"] == "175.00"
    cleared = change(1, "clear")
    assert cleared["status"] == "cleared" and not cleared["last_verified"]
    assert not cleared["source_url"] and not cleared["collected_at"]
    assert ok(api.get("/v1/products/h100"))["reference_count"] == 0
    execute(api, job(api))
    assert not current()["reference_usd"]
    assert change(2, "auto")["reference_usd"] == "150.00"


def test_retained_foreign_price_uses_current_cross_without_creating_read_side_effects(api, monkeypatch):
    configure(api)
    day = f"/admin/fx/{today()}"
    ok(api.put(day, json={"rate": "7", "expected_version": 0}))
    monkeypatch.setattr(pi, "run", lambda *_: offer("20.50", "GBP"))
    execute(api, job(api))
    with db() as conn:
        conn.execute("UPDATE observation SET expires=now()-interval '2 hours'")
    monkeypatch.setattr(
        pi, "run", lambda *_: pi.Report({"status": "missing", "reason": "询价"}, pages={URL: "call"})
    )
    execute(api, job(api))
    retained = ok(api.get(PRICES))[2]
    assert retained["status"] == "expired" and retained["refresh_status"] == "missing"
    assert retained["original_currency"] == "GBP" and retained["original_amount"] == "20.50"
    assert retained["conversion_status"] == "missing_cross_rate" and not worker.claim()
    with db() as conn:
        assert fx.missing_currencies(conn, today()) == ["GBP"]
    ok(api.put(day + "/cross/GBP", json={"source": "fixture", "usd_per_unit": "1.20"}))
    detail = ok(api.get("/v1/products/h100"))
    row = detail["references"][2]
    assert row["reference_usd"] == "24.60" and row["reference_cny"] == "172.20"
    assert row["last_verified"]["reference_usd"] == detail["global_reference_min_usd"]
    assert row["collected_at"] == retained["collected_at"] and not worker.claim()
    with db() as conn:
        assert not fx.missing_currencies(conn, today())


def test_review_is_requested_per_region_and_a_failed_draft_never_replaces_a_quote(api, monkeypatch):
    configure(api)
    monkeypatch.setattr(pi, "run", lambda *_: offer("35"))
    execute(api, job(api))
    draft = offer("100")
    draft.payload["delivery"] = "draft"
    monkeypatch.setattr(pi, "run", lambda *_: draft)
    monkeypatch.setattr(pi, "review", lambda *_: pi.Report({"decisions": []}))
    result = execute(api, job(api))["result"]
    assert result["status"] == "review_pending" and result["reason"] == "review_incomplete"
    assert result["draft"]["quote"]["amount"] == "100"
    assert "quote" not in result
    row = ok(api.get("/v1/products/h100/references"))[2]
    assert row["reference_usd"] == "35.00" and row["refresh_status"] == "failed"


def test_scheduler_visibility_and_refresh_lead(api, monkeypatch):
    path = "/admin/collection-health"
    settings = "/admin/collection-settings"
    initial = ok(api.get(settings))
    assert initial["scheduler_enabled"] and initial["token_budget"] is None
    updated = ok(
        api.patch(
            settings, json={"scheduler_enabled": False, "token_budget": 8000, "expected_version": 1}
        )
    )
    assert updated["version"] == 2
    assert (
        api.patch(settings, json={"scheduler_enabled": True, "expected_version": 1}).status_code == 409
    )
    worker.tick()
    assert not worker.claim()
    restored = ok(
        api.patch(
            settings, json={"scheduler_enabled": True, "token_budget": None, "expected_version": 2}
        )
    )
    assert restored["token_budget"] is None
    changes = {
        "EUROPE": {
            "enabled": True,
            "instruction": "本地",
            "expected_version": 1,
            "valid_hours": 6,
            "interval_minutes": 360,
        }
    }
    ok(api.patch(RULE, json={"changes": changes}))
    assert ok(api.get(path))["mode"] == "offline"
    monkeypatch.setenv("SUPPLY_REFRESH_LEAD_MINUTES", "8")
    scheduling.heartbeat(uuid4(), True)
    info = ok(api.get(path))
    assert info["mode"] == "queue_only" and info["overdue_regions"] == ["EUROPE"]
    assert not worker.claim()
    scheduling.heartbeat(uuid4(), False)
    worker.tick()
    info = ok(api.get(path))
    assert info["mode"] == "scheduled" and not info["overdue_regions"]
    with db() as conn:
        remaining = conn.execute(
            "SELECT extract(epoch from (due-now()))/60 AS mins FROM market_rule WHERE region='EUROPE'"
        ).fetchone()["mins"]
        assert 351 < remaining <= 352
        conn.execute("UPDATE worker_heartbeat SET last_seen=now()-interval '1 day'")
    assert ok(api.get(path))["mode"] == "offline"


def test_usage_budget_does_not_trigger_unscheduled_model_calls(api, monkeypatch):
    monkeypatch.setenv("PI_TOKEN_BUDGET", "100")
    run = pi.run
    configure(api)

    def model(skill, context):
        usage.record(skill, {"usage": {"input": 85, "output": 20}})
        return pi.Report(
            {"status": "missing", "request_followup": True, "reason": "继续"}, pages={URL: "no quote"}
        )

    monkeypatch.setattr(pi, "run", model)
    result = execute(api, job(api))["result"]
    assert result["continuation_stopped"] == "token_budget_exhausted"
    assert not worker.claim()
    summary = ok(api.get("/admin/agent-usage"))
    assert summary["usage"]["total"] == 105 and summary["metered_groups"] == 1
    assert summary["budget_reached_groups"] == 1
    assert ok(api.get("/admin/agent-usage", params={"day": "2000-01-01"}))["usage"] is None
    with usage.measure():
        usage.inherit(result)
        assert usage.remaining() == 0
        with pytest.raises(pi.ResearchError, match="token_budget_exhausted"):
            run("any", {})


def test_history_and_source_directories_are_not_in_the_initial_prompt(tmp_path, monkeypatch):
    def environment(work, *, skill):
        (work / "web-search.json").write_text("{}", encoding="utf8")
        return "fixture", {}

    monkeypatch.setattr(runtime, "environment", environment)
    profile = runtime.profile(tmp_path, "gpu-reference-price")
    assert "markets.md" in profile.library
    assert "Catalyst Data Solutions" not in profile.skill_path.read_text(encoding="utf8")
    history = [f"https://merchant.example/{n}" for n in range(500)]
    env = {}
    task = runtime.task_inputs(
        tmp_path, env, {"regions": [{"previous_links": runtime.Attachment(history)}]}, profile.library
    )
    assert len(json.dumps(task)) < 300 and "merchant.example" not in json.dumps(task)
    pointer = task["regions"][0]["previous_links"]
    assert pointer["count"] == 500
    data = json.loads((tmp_path / "resources.json").read_text(encoding="utf8"))
    assert data[pointer["resource"]] == history
    assert any("Catalyst Data Solutions" in row["text"] for row in data["markets.md"])
    refs = json.loads((tmp_path / "page-refs.json").read_text(encoding="utf8"))
    assert all(k.startswith("s") and value.startswith("https://") for k, value in refs.items())
    assert any("catalystdatasolutionsinc.com" in value for value in refs.values())


def test_budget_follows_the_worker_and_counts_completed_turns_after_cancellation(api, monkeypatch):
    configure(api)
    monkeypatch.setenv("PI_TOKEN_BUDGET", "250")
    path = "/admin/collection-settings"
    ok(api.patch(path, json={"expected_version": 1, "token_budget": 120}))

    def run(skill, context):
        assert usage.remaining() == 120
        usage.record(skill, {"usage": {"totalTokens": 90}})
        assert usage.remaining() == 30
        configure(api, 2)
        return offer("20.00")

    monkeypatch.setattr(pi, "run", run)
    assert execute(api, job(api))["state"] == "cancelled"
    totals = ok(api.get("/admin/agent-usage"))
    assert totals["metered_groups"] == 1 and totals["usage"]["total"] == 90


def test_unconfigured_scheduler_preserves_operator_choice_and_explicit_long_intervals(api, monkeypatch):
    monkeypatch.setenv("PI_MAX_FOLLOWUPS", "0")
    assert not worker.needs_market_followup(
        {"kind": "market", "attempts": 1}, {"status": "missing", "request_followup": True}, False
    )
    settings = ok(
        api.patch(
            "/admin/collection-settings", json={"scheduler_enabled": False, "expected_version": 1}
        )
    )
    assert settings["scheduler_enabled"] is False
    ok(
        api.patch(
            RULE,
            json={
                "changes": {
                    "EUROPE": {
                        "expected_version": 1,
                        "instruction": "目标",
                        "valid_hours": 1,
                        "interval_minutes": 120,
                    }
                }
            },
        )
    )
    scheduling.heartbeat(uuid4(), False)
    worker.tick()
    state = ok(api.get("/admin/collection-health"))
    assert state["mode"] == "queue_only" and state["interval_exceeds_validity"] == ["EUROPE"]
    assert not worker.claim()
    monkeypatch.setattr(pi, "run", lambda *_: offer("80"))
    assert execute(api, job(api))["state"] == "done"
    assert not worker.claim()
