"""Opt-in, end-to-end Pi acceptance in the fixture's isolated PostgreSQL schema."""

import os
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal, localcontext
from zoneinfo import ZoneInfo

import pytest
from test_jobs import ok

from app.jobs import scheduling, worker
from app.storage.db import db, today

pytestmark = pytest.mark.skipif(
    os.getenv("SUPPLY_LIVE") != "1" and os.getenv("SUPPLY_LIVE_ALL") != "1",
    reason="Paid live collection is opt-in. Use SUPPLY_LIVE=1 for the small live check.",
)


def drain():
    def consume(_):
        while batch := worker.claim_batch():
            worker.process_batch(batch)

    workers = int(os.environ.get("SUPPLY_WORKERS", "3"))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        list(pool.map(consume, range(workers)))


def money(x):
    return str(x.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def check_reference(row, task, fixing):
    evidence = task["result"]
    if evidence["status"] == "missing":
        if previous := row["last_verified"]:
            assert row["needs_refresh"] and row["refresh_status"] == "missing"
            assert all(row[key] == value for key, value in previous.items())
        else:
            assert row["status"] == "missing" and row["collected_at"]
            assert row["reference_usd"] is None and row["reference_cny"] is None
        return
    assert row["status"] == "fresh" and row["collected_at"]
    assert row["source_url"] == evidence["quote"]["url"] and row["source_url"] in evidence["read_urls"]
    assert evidence["delivery"] == "final"
    review = evidence.get("review", {})
    assert row["region"] not in review.get("pending", [])
    assert all(
        d["placement"] == "quote"
        for d in review.get("decisions", [])
        if d["region_id"] == row["region"]
    )
    assert row["merchant"] and row["source_role"]
    currency = row["original_currency"]
    assert currency == evidence["quote"]["currency"]
    assert row["adopted_rate"] == fixing["rate"]
    with localcontext() as ctx:
        ctx.prec = 54
        rate = Decimal(fixing["rate"]) if fixing["rate"] else None
        for suffix in ("", "_max"):
            original = evidence["quote"].get("amount" + suffix)
            if original is None:
                assert suffix and all(
                    row[key + suffix] is None
                    for key in ("original_amount", "reference_usd", "reference_cny")
                )
                continue
            value = Decimal(str(original))
            assert row["original_amount" + suffix] == money(value)
            if currency == "USD":
                usd = value
            elif currency == "CNY":
                usd = value / rate if rate else None
            elif row["cross_rate"]:
                usd = value * Decimal(row["cross_rate"]["usd_per_unit"])
            else:
                assert row["conversion_status"] == "missing_cross_rate"
                usd = None
            cny = value if currency == "CNY" else usd * rate if usd and rate else None
            assert row["reference_usd" + suffix] == (money(usd) if usd is not None else None)
            assert row["reference_cny" + suffix] == (money(cny) if cny is not None else None)


def check_coverage(rows, expected):
    """A full live run must expose missing products, markets and currency conversions."""
    incomplete = {
        key: (row["status"], row["conversion_status"])
        for key, row in rows.items()
        if row["status"] != "fresh" or not row["reference_cny"] or not row["reference_usd"]
    }
    assert rows.keys() == expected
    assert not incomplete, incomplete


def check_news(api, task):
    res = task["result"]
    assert res["added"] > 0
    for article in res["items"]:
        assert article["url"] in res["read_urls"]
    for ident in res["article_ids"]:
        private = ok(api.get(f"/admin/news/{ident}"))
        if private["visible"]:
            public = ok(api.get(f"/v1/news/{ident}"))
            assert all(private[key] == val for key, val in public.items())
        if private["published_at"]:
            instant = datetime.fromisoformat(private["published_at"])
            assert (
                instant.astimezone(ZoneInfo("Asia/Shanghai")).strftime("%Y-%m-%d %H:%M")
                == private["publication_display"]
            )
        else:
            assert private["publication_display"] == private["published_on"]
        assert private["body_image"] in private["markdown"]
        for link in {private["body_image"], private["cover"]}:
            picture = api.get(link)
            assert picture.is_success and picture.headers["content-type"].startswith("image/")


def test_live_research(api):
    full = os.getenv("SUPPLY_LIVE_ALL") == "1"
    rules = ok(api.get("/admin/market-rules"))["items"]
    products = ok(api.get("/v1/products"))["items"]
    assert products and rules
    changes = {
        r["region"]: {
            "expected_version": r["version"],
            "enabled": True,
            "instruction": f"查询{r['label']}市场当前单件实物公开参考价，保留原币和销售条件。",
        }
        for r in (rules if full else rules[:2])
    }
    ok(api.patch("/admin/market-rules", json={"changes": changes}))
    submitted = []
    for kind, body in (
        ("fx", {}),
        ("news", {"backfill_days": 7}),
        ("market", {} if full else {"sku": products[0]["sku"]}),
    ):
        submitted += ok(api.post(f"/admin/{kind}-runs", json=body))["job_ids"]
    drain()
    with db() as conn:
        scheduling.ensure_market_rates(conn)
    drain()
    tasks = [ok(api.get(f"/admin/runs/{ident}")) for ident in submitted]
    fixing = ok(api.get(f"/admin/fx/{today()}"))
    counts = Counter()
    rows = {}
    for task in tasks:
        result = task["result"]
        print(
            task["kind"],
            task.get("sku"),
            task["target"],
            task["state"],
            result.get("status") or result.get("outcome"),
            result.get("elapsed_ms"),
            (result.get("quote") or {}).get("url"),
            result.get("reason"),
        )
        assert task["state"] == "done" and result["skill_revision"]
        if task["kind"] == "news":
            check_news(api, task)
        elif task["kind"] == "market":
            path = f"/products/{task['sku']}/references"
            owners = ok(api.get("/admin" + path))
            publics = ok(api.get("/v1" + path))
            assert len(owners) == len(publics) == len(rules)
            row = next(r for r in publics if r["region"] == task["target"])
            owner = next(r for r in owners if r["region"] == task["target"])
            assert all(owner[k] == v for k, v in row.items())
            check_reference(row, task, fixing)
            counts[row["status"]] += 1
            rows[task["sku"], task["target"]] = row
        elif result["status"] == "quoted":
            assert fixing["rate"] == result["rate"] and fixing["source_url"] in result["read_urls"]
            assert str(fixing["day"]) == result["source_day"]
    print(dict(counts))
    if full:
        with db() as conn:
            products = conn.execute("SELECT sku FROM product WHERE active").fetchall()
        check_coverage(rows, {(p["sku"], region) for p in products for region in changes})
    assert counts["fresh"] > 0
