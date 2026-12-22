"""Explicit live acceptance. Run separately with a configured model and an isolated _test DB."""

from concurrent.futures import ThreadPoolExecutor

from test_jobs import ok

from app.jobs import worker
from app.storage.db import today


def test_live_research(api):
    ok(
        api.patch(
            "/admin/market-rules",
            json={
                "changes": {
                    "NORTH_AMERICA": {
                        "expected_version": 1,
                        "instruction": "查询北美市场当前单卡公开采购参考价。",
                    },
                    "EUROPE": {
                        "expected_version": 1,
                        "instruction": "查询欧洲市场当地单卡采购报价，保留原币。",
                    },
                }
            },
        )
    )
    jobs = []
    for kind, params in [("fx", {}), ("market", {"sku": "l4"}), ("news", {"source_id": "industry"})]:
        jobs += ok(api.post(f"/admin/{kind}-runs", json=params))["job_ids"]
    groups = []
    while group := worker.claim_batch():
        groups.append(group)
    with ThreadPoolExecutor(max_workers=3) as pool:
        list(pool.map(worker.process_batch, groups))
        while group := worker.claim_batch():
            worker.process_batch(group)
    tasks = [ok(api.get(f"/admin/runs/{ident}")) for ident in jobs]
    for task in tasks:
        data = task["result"]
        print(
            task["kind"],
            task["target"],
            task["state"],
            data.get("elapsed_ms"),
            data.get("status"),
            data.get("reason"),
            data.get("rate"),
            len(data.get("cross_rates", {})),
            data.get("quote"),
            [i["url"] for i in data.get("items", [])],
            [c["tool"] for c in data.get("calls", [])],
            data.get("read_urls") if task["state"] == "failed" else None,
        )
    assert all(j["state"] == "done" for j in tasks)
    fixing = ok(api.get(f"/admin/fx/{today()}"))
    if tasks[0]["result"]["status"] == "quoted":
        assert fixing["rate"] == tasks[0]["result"]["rate"]
        assert fixing["source_url"] in tasks[0]["result"]["read_urls"]
    quotes = ok(api.get("/v1/products/l4/references"))
    assert any(q["original_amount"] for q in quotes)
    for q in quotes:
        if q["original_amount"]:
            print(q["region"], q["reference_usd"], q["reference_cny"], q["source_url"])
    assert tasks[-1]["result"]["added"] > 0
    for article in tasks[-1]["result"]["items"]:
        assert article["url"] in tasks[-1]["result"]["read_urls"]
