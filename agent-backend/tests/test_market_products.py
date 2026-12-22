"""Market research is scoped to a product definition, not to demo SKUs."""

from test_jobs import URL, offer, ok
from test_web_research import enable

from app.agents import market, pi
from app.jobs import worker
from app.storage.db import db, today


def test_unknown_model_and_changed_product_only_use_current_sources(api, monkeypatch):
    enable(api)
    data = {
        "brand": "Example Silicon",
        "name": "Atlas 144",
        "series": "Compute",
        "unit": "卡",
        "specs": {"显存": "144GB", "接口": "PCIe"},
    }
    created = ok(api.post("/admin/products", json=data))
    sku = created["sku"]
    url = "/admin/products/" + sku
    refs = url + "/references"
    public = "/v1/products/" + sku
    assert created["model_revision"] == 1
    assert ok(api.get("/v1/products", params={"q": "Example Silicon Atlas"}))["total"] == 1
    assert not ok(api.get("/v1/products", params={"q": "NVIDIA Atlas"}))["total"]

    def first_batch(skill, context):
        assert context["product"] == {**data, "sku": sku}
        assert all(not r["previous_links"] for r in context["regions"])
        raw = offer("900.25")
        raw.payload = {
            "sku": sku,
            "regions": [{**raw.payload, "region_id": r["region_id"]} for r in context["regions"]],
        }
        return raw

    monkeypatch.setattr(pi, "run", first_batch)
    ok(api.post("/admin/market-runs", json={"sku": sku}))
    batch = worker.claim_batch()
    assert len(batch) == 4
    worker.process_batch(batch)
    assert all(row["reference_usd"] == "900.25" for row in ok(api.get(refs)))
    ok(api.patch(refs, json={"changes": {"EUROPE": {"expected_version": 0, "value": "800"}}}))
    changed = ok(api.patch(url, json={"expected_version": 1, "domestic": 3}))
    changed = ok(
        api.put(
            url + "/platform-price",
            json={"expected_version": changed["version"], "platform_price_cny": "999"},
        )
    )
    assert changed["model_revision"] == 1
    assert ok(api.get(public))["references"][2]["reference_usd"] == "800.00"

    old = ok(api.post("/admin/market-runs", json={"sku": sku}))["job_ids"]
    job = worker.claim()
    replacement = {
        **data,
        "name": "Atlas Next",
        "brand": "Future Silicon",
        "series": "New range",
        "unit": "模组",
        "specs": {"显存": "256GB", "接口": "OAM"},
    }

    def edit_in_flight(skill, context):
        ok(api.patch(url, json={**replacement, "expected_version": changed["version"]}))
        return offer("123.45")

    monkeypatch.setattr(pi, "run", edit_in_flight)
    worker.process_one(job)
    assert all(ok(api.get("/admin/runs/" + i))["state"] == "cancelled" for i in old)
    item = ok(api.get(public))
    assert item["model_revision"] == 2 and item["reference_count"] == 0
    assert all(row["status"] == "awaiting_collection" for row in ok(api.get(refs)))
    assert ok(api.get(refs + "/EUROPE/history"))[0]["model_revision"] == 1

    def revised(skill, context):
        assert context["product"] == {**replacement, "sku": sku}
        assert context["previous_links"] == [] and "source_urls" not in context
        assert context["regional_sites"] == []
        return offer("725.50")

    monkeypatch.setattr(pi, "run", revised)
    ok(api.post("/admin/market-runs", json={"sku": sku, "region": "EUROPE"}))
    assert worker.once()
    assert ok(api.get(public))["references"][2]["reference_usd"] == "725.50"
    ok(api.patch(refs, json={"changes": {"EUROPE": {"expected_version": 0, "value": "850"}}}))
    assert ok(api.get(public))["references"][2]["reference_usd"] == "850.00"
    with db() as conn:
        assert (
            conn.execute("SELECT count(*) AS n FROM manual_price WHERE sku=%s", (sku,)).fetchone()["n"]
            == 2
        )
    # A change of capacity alone, even without a rename, is a new market identity.
    updated = ok(api.patch(url, json={"specs": {"显存": "384GB"}, "expected_version": item["version"]}))
    assert updated["model_revision"] == 3 and ok(api.get(public))["reference_count"] == 0


def test_formatted_cents_match_only_the_selected_amount_on_the_selected_page():
    import pytest

    raw = offer("999.99")
    raw.payload["quote"]["evidence"] = "$ **999**<sup>.99</sup>"
    raw.pages[URL] = "USD 999.99"
    result = market.price_result(raw.payload, raw, "NORTH_AMERICA")
    assert result.quote.evidence == "999.99"
    raw.pages[URL] = "USD 1999.99"
    raw.pages[URL + "-other"] = "USD 999.99"
    with pytest.raises(pi.ResearchError, match="original_evidence_missing"):
        market.price_result(raw.payload, raw, "NORTH_AMERICA")


def test_timeout_can_resume_from_actual_receipts(monkeypatch):
    import json

    monkeypatch.setenv("PI_CORRECTIONS", "1")
    turns = []

    def run(skill, context, timeout=None):
        turns.append(context)
        if len(turns) == 1:
            received = {
                "type": "tool_execution_end",
                "toolName": "fetch_content",
                "toolCallId": "page",
                "result": {"structuredContent": {"urls": [{"url": URL, "content": "USD 123.00"}]}},
            }
            return pi.decode(
                b"\n".join(
                    json.dumps(item).encode()
                    for item in [
                        {"type": "tool_execution_start", "toolCallId": "page", "args": {"url": URL}},
                        received,
                    ]
                ),
                10,
                partial=True,
            )
        assert 0 < timeout <= pi.time_budget()
        assert context["correction"]["validation_error"] == "agent_timeout"
        answer = offer("123.00").payload
        answer["quote"]["evidence"] = "123.00"
        return pi.decode(
            json.dumps(
                {
                    "type": "message_end",
                    "message": {
                        "role": "assistant",
                        "content": [{"type": "text", "text": json.dumps(answer)}],
                    },
                }
            ).encode(),
            50,
        )

    monkeypatch.setattr(pi, "run", run)
    report, raw = market.collect({"region_id": "EUROPE"})
    assert report.quote.amount == 123 and len(turns) == 2
    assert raw.pages[URL].strip() == "USD 123.00" and raw.calls[0]["read_urls"] == [URL]


def test_new_product_search_never_requires_a_source_directory(monkeypatch):
    product = {"sku": "created-just-now", "name": "Future product"}
    requested = {"product": product, "region_id": "REGION", "region": "新区域", "candidate_urls": [URL]}

    def inspect(skill, context):
        assert skill == "gpu-reference-price"
        assert context["product"] == product and context["candidate_urls"] == [URL]
        assert "response_schema" in context
        return offer("177")

    monkeypatch.setattr(pi, "run", inspect)
    result, _ = market.collect(requested)
    assert result.quote.amount == 177


def test_unverified_inquiry_link_does_not_fail_or_publish_a_price():

    raw = pi.Report({}, pages={URL: "model no price"})
    for url, text in [(URL, "invented"), (URL + "-different", "model")]:
        payload = {
            "status": "missing",
            "reason": "询价",
            "listing": {"merchant": "shop", "url": url, "evidence": text},
        }
        result = market.price_result(payload, raw, "CN_MAINLAND")
        assert result.status == "missing" and result.quote is None
        if url == URL:
            assert result.listing.url == URL and result.listing.evidence is None
            assert result.listing.source_note == text
        else:
            assert result.listing is None


def test_real_range_and_unpriced_listing_are_independent(api, monkeypatch):
    enable(api)
    ok(api.put(f"/admin/fx/{today()}", json={"expected_version": 0, "rate": "7.0000"}))
    job = {"sku": "l4", "region": "CN_MAINLAND"}
    raw = offer("700.00", "CNY")
    raw.pages[URL] = "L4 卡 ¥700.00 – ¥840.00"
    raw.payload["quote"].update(evidence="700.00", amount_max="840.00", evidence_max="840.00")
    monkeypatch.setattr(pi, "run", lambda *a: raw)
    ok(api.post("/admin/market-runs", json=job))
    assert worker.once()
    for prefix in ("/admin", "/v1"):
        row = ok(api.get(prefix + "/products/l4/references"))[0]
        assert (row["reference_usd"], row["reference_usd_max"]) == ("100.00", "120.00")
        assert (row["reference_cny"], row["reference_cny_max"]) == ("700.00", "840.00")
        assert row["original_amount_max"] == "840.00"
    assert ok(api.get("/v1/products/l4"))["starting_at"]
    previous = row
    inquiry = URL + "/inquiry"
    listing = {"merchant": "Example", "url": inquiry, "evidence": "L4 联系询价"}
    raw = pi.Report(
        {"status": "missing", "reason": "仅接受询价", "listing": listing},
        pages={inquiry: "L4 联系询价"},
    )
    ok(api.post("/admin/market-runs", json=job))
    assert worker.once()
    row = ok(api.get("/v1/products/l4/references"))[0]
    assert row["refresh_status"] == "missing" and row["needs_refresh"]
    assert row["source_url"] == URL and row["merchant"] == previous["merchant"]
    assert row["collected_at"] == previous["collected_at"]
    assert row["last_verified"]["reference_usd_max"] == "120.00"
    assert row["reference_usd"] == "100.00" and row["original_amount_max"] == "840.00"
    assert row["reference_cny_max"] == "840.00"
    history = ok(api.get("/admin/products/l4/references/CN_MAINLAND/history"))
    assert history[0]["evidence"]["listing"]["url"] == inquiry


def test_older_candidate_can_be_revisited_without_importing_its_price(api, monkeypatch):
    enable(api)
    body = {"sku": "l4", "region": "EUROPE"}
    raw = pi.Report(
        {"status": "missing", "reason": "暂无价格", "candidates": [{"url": URL, "reason": "往期 655"}]},
        pages={URL: "product"},
    )
    monkeypatch.setattr(pi, "run", lambda *args: raw)
    ok(api.post("/admin/market-runs", json=body))
    assert worker.once()
    ok(api.post("/admin/market-runs", json=body))
    new = worker.prepare(worker.claim())[2]
    assert new["previous_links"] == [URL] and "previous_url" not in new
    assert "655" not in str(new)
