"""Offline regressions for the Beijing date boundary, real PostgreSQL, no live Pi."""

from datetime import datetime, time, timedelta

from test_agent_tasks import fixing, submit
from test_jobs import PRICES, URL, configure, execute, job, offer, ok

from app.agents import pi
from app.api import products
from app.domain import fx
from app.jobs import scheduling, worker
from app.storage.db import ROOT, db, one, today

PRODUCT = "/admin/products/h100"
PLAN = "/admin/fx-schedule"


def test_independent_prices_survive_stock_import_and_withdrawal(api, monkeypatch):
    day = today()
    yesterday = day - timedelta(days=1)
    with db() as conn:
        conn.execute(
            "INSERT INTO daily(sku,day,floor,retail) VALUES ('h100',%s,151800,168000)",
            (yesterday,),
        )
    owner = ok(api.get(PRODUCT))
    assert owner["owner_floor_cny"] == "151800.00"
    assert owner["owner_floor_day"] == owner["platform_price_day"] == str(yesterday)
    public = ok(api.get("/v1/products/h100"))
    assert public["platform_price_cny"] == "168000.00"
    assert not {"owner_floor_cny", "owner_floor_day"}.intersection(public)
    ok(api.patch(PRODUCT, json={"expected_version": owner["version"], "domestic": 8}))
    with db() as conn:
        assert not one(conn, "SELECT * FROM daily WHERE sku='h100' AND day=%s", (day,))

    csv = "型号,今日底价,国内仓库存,海外仓库存\nH100 SXM,152300,7,1"
    batch = ok(api.post("/admin/quote-imports/preview", json={"content": csv}))
    assert batch["changes"][0]["before"]["owner_floor_cny"] == "151800.00"
    ok(api.post(f"/admin/quote-imports/{batch['id']}/apply"))
    updated = ok(api.get(PRODUCT))
    assert updated["owner_floor_day"] == str(day)
    assert updated["platform_price_day"] == str(yesterday)
    assert updated["platform_price_cny"] == "168000.00"
    assert updated["owner_floor_cny"] == "152300.00"

    def retail(version, amount):
        return ok(
            api.put(
                PRODUCT + "/platform-price",
                json={
                    "expected_version": version,
                    "platform_price_cny": amount,
                },
            )
        )

    removed = retail(updated["version"], None)
    monkeypatch.setattr(products, "today", lambda: day + timedelta(days=1))
    assert ok(api.get("/v1/products/h100"))["platform_price_cny"] is None
    assert ok(api.get(PRODUCT))["owner_floor_cny"] == "152300.00"
    assert retail(removed["version"], "0")["platform_price_cny"] == "0.00"
    monkeypatch.setattr(products, "today", lambda: day + timedelta(days=2))
    row = ok(api.get("/v1/products", params={"q": "H100 SXM"}))["items"][0]
    assert row["platform_price_cny"] == "0.00"
    assert row["platform_price_day"] == str(day + timedelta(days=1))
    assert (row["domestic"], row["overseas"]) == (7, 1)


def test_upgrade_recovers_legacy_withdrawals_without_losing_other_prices(api):
    with db() as conn:
        # Recreate the two old columns' meanings in this test's private schema.
        conn.execute("ALTER TABLE daily DROP COLUMN retail_withdrawn")
        conn.execute("ALTER TABLE run DROP COLUMN fx_scheduled")
        conn.execute(
            """INSERT INTO daily(sku,day,floor,retail)
            SELECT sku,%s,70,90 FROM product""",
            (today() - timedelta(days=1),),
        )
        conn.execute(
            """INSERT INTO daily(sku,day,floor,retail)
            VALUES ('h100',%s,72,95),('h200',%s,73,NULL),('l4',%s,NULL,NULL)""",
            (today(),) * 3,
        )
        conn.execute("UPDATE daily SET retail=NULL WHERE sku='h100' AND day=%s", (today(),))
        conn.execute("UPDATE daily SET floor=71 WHERE sku='l4' AND day=%s", (today(),))
        conn.execute("UPDATE fx_schedule SET due=due+interval '1 day'")
        conn.execute(
            """INSERT INTO run(kind,target,version,created,state,result)
            VALUES ('fx',%s,1,%s,'done','{"status":"missing"}')""",
            (today().isoformat(), fx.at(today(), time(3, 44))),
        )
        conn.execute((ROOT / "migrations/018_price_continuity.sql").read_text(encoding="utf8"))
        assert one(conn, "SELECT due FROM fx_schedule")["due"] == fx.at(today(), time(9, 20))
    items = {p["sku"]: p for p in ok(api.get("/admin/products"))["items"]}
    assert items["h100"]["platform_price_cny"] is None
    assert items["l4"]["platform_price_cny"] is None
    assert items["l4"]["owner_floor_cny"] == "71.00"
    assert items["h200"]["platform_price_cny"] == "90.00"


def test_previous_rates_keep_true_dates_manual_version_and_empty_history(api, monkeypatch):
    day = today()
    previous = day - timedelta(days=3)
    path = f"/admin/fx/{day}"
    with db() as conn:
        conn.execute(
            """INSERT INTO fx(day,version,rate) VALUES (%s,1,6.9),(%s,2,7),(%s,1,8)""",
            (previous, previous, day + timedelta(days=1)),
        )
        conn.execute(
            """INSERT INTO cross_rate(currency,day,usd_per_unit,source)
              VALUES ('EUR',%s,1.1,'bank'),('EUR',%s,1.3,'future')""",
            (previous, day + timedelta(days=1)),
        )
    selected = ok(api.get(path))
    assert selected["day"] == str(day) and selected["version"] == 0
    assert selected["source_version"] == 2 and selected["source_day"] == str(previous)
    assert selected["carried_forward"] and selected["rate"] == "7.0000"
    assert ok(api.get(path + "/history")) == []
    assert ok(api.get(f"/admin/fx/{day - timedelta(days=1)}"))["rate"] is None
    assert ok(api.get("/v1/products"))["fx"] == selected
    configure(api)
    monkeypatch.setattr(pi, "run", lambda *_: offer("100", "EUR"))
    execute(api, job(api))
    row = ok(api.get(PRICES))[2]
    assert (row["reference_usd"], row["reference_cny"]) == ("110.00", "770.00")
    assert row["fx_day"] == row["cross_rate"]["day"] == str(previous)
    assert row["fx_version"] == 2
    assert row["evidence"]["fx_at_collection"]["carried_forward"]
    assert row["evidence"]["cross_at_collection"]["day"] == str(previous)
    with db() as conn:
        scheduling.ensure_market_rates(conn)
        assert not one(conn, "SELECT 1 FROM run WHERE kind='fx'")
        assert not one(conn, "SELECT 1 FROM fx WHERE day=%s", (day,))
    current = ok(api.put(path, json={"expected_version": 0, "rate": "7.1"}))
    assert current["version"] == 1 and not current["carried_forward"]
    assert ok(api.get(path + "/history")) == [current]
    assert api.put(path, json={"expected_version": 0, "rate": "7.2"}).status_code == 409
    # The daily publication can omit a currency. Retain its last known rate
    # until the independent supplemental lookup arrives.
    row = ok(api.get("/v1/products/h100/references"))[2]
    assert row["fx_day"] == str(day) and row["cross_rate"]["day"] == str(previous)
    assert row["reference_cny"] == "781.00"
    ok(api.put(path + "/cross/EUR", json={"usd_per_unit": "1.2", "source": "today"}))
    assert ok(api.get("/v1/products/h100"))["references"][2]["reference_cny"] == "852.00"


def test_early_market_and_manual_miss_cannot_steal_daily_run(api, monkeypatch):
    day = today()
    start = fx.at(day, time(9, 20))
    configure(api)
    with db() as conn:
        conn.execute("UPDATE news_source SET enabled=false")
        conn.execute("UPDATE market_rule SET due=now()+interval '1 day'")
        conn.execute("UPDATE fx_schedule SET due=%s", (start,))
        conn.execute("INSERT INTO fx(day,version,rate) VALUES (%s,1,7)", (day - timedelta(days=1),))

    # Use the real timer, changing only its clock. No sleep or network needed.
    instant = fx.at(day, time(3, 44))
    timer = scheduling.timer_ready
    monkeypatch.setattr(
        scheduling, "timer_ready", lambda c, r, d: timer(c, {**r, "instant": instant}, d)
    )
    before = ok(api.get(PLAN))
    price_id = job(api)
    worker.tick()
    worker.tick()
    price = worker.claim()
    assert str(price["id"]) == price_id and not worker.claim()
    monkeypatch.setattr(pi, "run", lambda *_: offer("210", "CNY"))
    worker.process_one(price)
    assert ok(api.get(PRICES))[2]["reference_usd"] == "30.00"
    monkeypatch.setattr(
        pi,
        "run",
        lambda *_: pi.Report({"status": "missing", "reason": "未发布"}, pages={URL: "yesterday"}),
    )
    assert execute(api, submit(api))["result"]["status"] == "missing"
    assert ok(api.get(PLAN)) == before
    instant = start
    worker.tick()
    worker.tick()
    scheduled = worker.claim()
    assert scheduled["fx_scheduled"] and not worker.claim()
    monkeypatch.setattr(pi, "run", lambda *_: fixing())
    worker.process_one(scheduled)
    result = ok(api.get(f"/admin/fx/{day}"))
    assert result["version"] == 1 and not result["carried_forward"]
    assert result["origin"] == "auto" and result["rate"] == "7.0000"
    plan = ok(api.get(PLAN))
    assert plan["last_day"] == str(day) and not plan["misses"]
    assert datetime.fromisoformat(plan["due"]) == start + timedelta(days=1)
    worker.tick()
    assert not worker.claim()


def test_retry_allowance_only_for_timer_and_never_past_midnight(api, monkeypatch):
    day = today()
    with db() as conn:
        conn.execute("UPDATE fx_schedule SET due=now(),retry_minutes=15,max_retries=2")
    instant = fx.at(day, time(9, 20))

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return instant.astimezone(tz)

    monkeypatch.setattr(fx, "datetime", Clock)
    monkeypatch.setattr(
        pi,
        "run",
        lambda *_: pi.Report({"status": "missing", "reason": "未发布"}, pages={URL: "yesterday"}),
    )

    def miss():
        with db() as conn:
            conn.execute("UPDATE fx_schedule SET due=now()")
            ident = scheduling.schedule(conn, "fx", due_only=True)["job_id"]
        assert execute(api, str(ident))["result"]["status"] == "missing"
        return ok(api.get(PLAN))

    for attempts in [1, 2]:
        state = miss()
        assert state["misses"] == attempts
        instant += timedelta(minutes=15)
        assert datetime.fromisoformat(state["due"]) == instant
        execute(api, submit(api))
        assert ok(api.get(PLAN)) == state
    tomorrow = fx.at(day + timedelta(days=1), time(9, 20))
    exhausted = miss()
    assert not exhausted["misses"] and datetime.fromisoformat(exhausted["due"]) == tomorrow
    instant = fx.at(day, time(23, 58))
    late = miss()
    assert late == exhausted


def test_restart_before_morning_reanchors_old_plan(api):
    day = today()
    with db() as conn:
        row = one(conn, "UPDATE fx_schedule SET due=now()-interval '1 day',misses=1 RETURNING *")
        row["instant"] = fx.at(day, time(0, 5))
        assert not scheduling.timer_ready(conn, row, day)
        reset = one(conn, "SELECT * FROM fx_schedule")
        assert reset["misses"] == 0 and reset["due"] == fx.at(day, time(9, 20))
        reset["instant"] = fx.at(day, time(9, 20))
        assert scheduling.timer_ready(conn, reset, day)
