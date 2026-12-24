"""Offline regressions for the API ↔ Pi hand-off. No vendor lists or price fixtures in production."""

import json
from datetime import timedelta

import pytest
from test_agent_tasks import fixing
from test_jobs import URL, offer, ok
from test_news_collection import article
from test_web_research import enable

from app.agents import bulletin, events, market, pi, rates, resources, source_review, usage
from app.domain import media
from app.jobs import worker
from app.storage.db import db, today


def test_one_failed_site_does_not_turn_a_whole_batch_into_a_quota_failure():
    receipt = offer("19.70")
    receipt.calls = [{"tool": "fetch_content", "error_code": "search_rate_limited", "error": True}]
    receipt.payload = {
        "sku": "product",
        "regions": [
            {"region_id": "A", **receipt.payload},
            {"region_id": "B", "status": "unavailable", "reason": "only this page failed"},
        ],
    }
    receipt.submissions = [
        receipt.payload,
        {
            "sku": "other",
            "regions": [{"region_id": "A", "status": "missing", "reason": "wrong product"}],
        },
    ]
    receipt.payload = receipt.submissions[-1]
    results = market.regional_results(
        receipt, {"product": {"sku": "product"}, "regions": [{"region_id": "A"}, {"region_id": "B"}]}
    )
    assert str(results["A"].quote.amount) == "19.70"
    issue = results["B"]
    assert str(issue) == "research_unavailable" and issue.detail == "only this page failed"
    info = worker.failure_info(issue, receipt)
    assert info["agent_reason"] == issue.detail
    assert worker.needs_market_followup(
        {"kind": "market", "attempts": 1}, {**info, "batch_size": 2}, True
    )


def test_checkpoints_keep_completed_regions_and_correct_only_the_missing_target(monkeypatch):
    turns = []

    def model(skill, context, timeout=None):
        turns.append(context)
        if timeout is None:
            value = offer("75.40")
            value.payload = {"sku": "new", "regions": [{"region_id": "A", **value.payload}]}
            return value
        assert context["correction"]["issues"][0]["region_id"] == "B"
        assert context["response_keys"]["expected"] == ["B"]
        value = offer("99.10")
        value.payload = {
            "sku": "new",
            "regions": [{"region_id": "B", **value.payload}, {"region_id": "A", **value.payload}],
        }
        return value

    monkeypatch.setattr(pi, "run", model)
    jobs = [{"product": {"sku": "new"}, "region_id": key} for key in ("A", "B")]
    results, _ = market.price_batch(jobs)
    assert len(turns) == 2
    assert str(results["A"].quote.amount) == "75.40" and str(results["B"].quote.amount) == "99.10"


@pytest.mark.parametrize(
    ("amount", "token"),
    [
        ("35760.91", "35 760,91"),
        ("35250", "35\u202f250,00"),
        ("2330500", "23,30,500"),
        ("36880.79", "36.880,79"),
        ("30800.00", "30,800"),
        ("40500.50", "40’500.50"),
    ],
)
def test_currency_formatting_never_requires_reading_a_second_page(amount, token):
    value = offer(amount)
    value.pages[URL] = f"Price **{token}**\nterms and conditions"
    value.payload["quote"]["evidence"] = f"{token} ... conditions"
    quote = market.price_result(value.payload, value, "R").quote
    assert quote.evidence == " ".join(token.split())
    assert quote.market_evidence.endswith(value.payload["quote"]["evidence"])
    value.payload["quote"]["amount"] = "0.15"
    with pytest.raises(pi.SubmissionError, match="original_evidence_missing"):
        market.price_result(value.payload, value, "R")


@pytest.mark.parametrize(
    ("evidence", "page", "code"),
    [
        ("Sold out", "USD 100.00 Sold out", "original_evidence_missing"),
        ("999.99", "USD 1,999.99", "original_evidence_missing"),
        ("999.99", "USD 999.997", "original_evidence_missing"),
        ("999.99", "USD 1999.99", "original_evidence_missing"),
        ("999.99", "USD 999.99", "amount_evidence_mismatch"),
    ],
)
def test_price_cannot_be_taken_from_larger_tokens(evidence, page, code):
    data = offer("70" if code == "amount_evidence_mismatch" else "999.99")
    data.payload["quote"]["evidence"] = evidence
    data.pages[URL] = page
    with pytest.raises(pi.SubmissionError, match=code):
        market.price_result(data.payload, data, "R")


def test_error_html_cannot_become_a_receipt_but_successful_siblings_survive():
    raw = pi.Report({})
    sibling = URL + "/other"
    replies = [
        {"url": URL, "status": 429, "content": "price 375.00"},
        {"url": sibling, "status": 200, "content": "<p>new</p>"},
    ]
    events.receipt(
        raw,
        {"toolName": "fetch_content", "result": {"structuredContent": {"urls": replies}}},
        {"urls": [URL, sibling]},
    )
    events.receipt(
        raw,
        {
            "toolName": "get_search_content",
            "result": {
                "details": {"url": URL, "contentLength": 20},
                "content": [{"type": "text", "text": "title\n\nprice 375.00"}],
            },
        },
        {},
    )
    assert raw.unread_urls() == [URL] and raw.calls[0]["error_code"] == "search_rate_limited"
    assert set(raw.pages) == {sibling} and not raw.contains(URL, "375.00")
    views = [{"url": sibling, "text": "actual page text"}, {"url": URL, "text": "price 375.00"}]
    events.receipt(
        raw,
        {"toolName": "read_pages", "result": {"structuredContent": {"views": views}}},
        {"urls": [sibling, URL]},
    )
    assert raw.contains(sibling, "actual page text") and URL not in raw.pages


def test_valid_submissions_survive_late_broken_stream():
    frame = {"toolCallId": "id", "toolName": "submit_result"}
    stream = events.EventStream()
    stream.consume(json.dumps({**frame, "type": "tool_execution_start", "args": {"value": "receipt"}}))
    stream.consume(
        json.dumps({**frame, "type": "tool_execution_end", "result": {"details": {"submitted": True}}})
    )
    stream.consume('{"type":')
    result = stream.finish(15)
    assert result.payload == {"value": "receipt"} and result.interrupted


def test_bad_supplemental_rows_cannot_block_an_official_daily_fixing(api, monkeypatch):
    raw = fixing()
    raw.payload["rates"] += [
        {"base": "ABC", "quote": "CNY", "value": "888.09"},
        {"base": "EUR", "quote": "USD", "value": "4.20"},
        {"malformed": 1},
    ]
    monkeypatch.setattr(pi, "run", lambda *args: raw)
    ident = ok(api.post("/admin/fx-runs", json={}))["job_id"]
    assert worker.once()
    status = ok(api.get("/admin/runs/" + ident))
    assert status["state"] == "done" and status["result"]["outcome"] == "partial"
    assert set(status["result"]["applied_crosses"]) == {"JPY", "KRW"}
    assert len(status["result"]["omitted_rates"]) == 3
    assert ok(api.get(f"/admin/fx/{today()}"))["rate"] == "7.0000"
    assert ok(api.post("/admin/runs/" + ident + "/retry"))["job_id"] != ident


def test_same_fixing_can_repeat_an_identical_line_but_not_conflicting_rates(monkeypatch):
    raw = fixing()
    raw.payload["rates"].append(raw.payload["rates"][0])
    monkeypatch.setattr(pi, "run", lambda *args: raw)
    context = {"day": str(today())}
    assert len(rates.collect(context)[0].rates) == 4
    raw.payload["rates"].append({"base": "USD", "quote": "CNY", "value": "1.1"})
    with pytest.raises(pi.SubmissionError, match="ambiguous_pair"):
        rates.collect(context)


def test_disabled_schedule_or_deleted_source_cancels_only_its_own_jobs(api):
    enable(api)
    runs = ok(api.post("/admin/market-runs", json={"sku": "l4"}))["job_ids"]
    news = ok(api.post("/admin/news-runs", json={"source_id": "industry"}))["job_id"]
    fx = ok(api.post("/admin/fx-runs", json={}))["job_id"]
    assert worker.claim()["kind"] == "fx"
    ok(api.patch("/admin/fx-schedule", json={"enabled": False, "expected_version": 1}))
    ok(api.delete("/admin/news-sources/industry?expected_version=1"))
    ok(
        api.patch(
            "/admin/market-rules",
            json={"changes": {"EUROPE": {"enabled": False, "expected_version": 2}}},
        )
    )
    jobs = {row["id"]: row for row in ok(api.get("/admin/runs"))["items"]}
    assert jobs[fx]["state"] == jobs[news]["state"] == "cancelled"
    assert all(
        jobs[k]["state"] == ("cancelled" if jobs[k]["target"] == "EUROPE" else "queued") for k in runs
    )
    with db() as c:
        assert c.execute("SELECT due FROM fx_schedule WHERE id").fetchone()["due"] is None
        c.execute("UPDATE run SET state='cancelled' where state='queued'")
        c.execute("UPDATE market_rule SET enabled=false")
    worker.tick()
    assert not worker.claim()


def test_idempotent_edit_keeps_live_news_task_and_progress(api):
    ident = ok(api.post("/admin/news-runs", json={"source_id": "industry"}))["job_id"]
    before = ok(api.get("/admin/news-sources"))["items"][0]
    saved = ok(
        api.patch(
            "/admin/news-sources/industry",
            json={"expected_version": before["version"], "name": before["name"]},
        )
    )
    assert saved == before
    assert ok(api.get("/admin/runs/" + ident))["state"] == "queued"
    ok(
        api.patch(
            "/admin/news-sources/industry",
            json={"expected_version": before["version"], "instruction": "new scope"},
        )
    )
    assert ok(api.get("/admin/runs/" + ident))["state"] == "cancelled"


def test_pi_continuation_keeps_previous_articles_and_correct_publication_precision(api, monkeypatch):
    first = article(1, published_on=str(today()), delivery="final")
    second = article(2, published_on=str(today() - timedelta(days=1)), delivery="final")
    turns = []

    def run(skill, context, timeout=None):
        turns.append(skill)
        if context["window"]["mode"] != "resume":
            return pi.Report(
                {"items": [first], "more": True, "continuation": "next page", "request_followup": True},
                pages={first["url"]: "original"},
            )
        assert [r["url"] for r in context["known_articles"]] == [first["url"]]
        assert context["continuation"].strip() == "next page"
        return pi.Report(
            {"items": [second], "more": False},
            pages={first["url"]: "original", second["url"]: "original"},
        )

    monkeypatch.setattr(pi, "run", run)
    run_id = ok(api.post("/admin/news-runs", json={"source_id": "industry", "backfill_days": 2}))[
        "job_id"
    ]
    assert worker.once()
    assert ok(api.get("/admin/runs/" + run_id))["state"] == "queued"
    assert worker.once()
    task = ok(api.get("/admin/runs/" + run_id))
    assert task["state"] == "done" and task["result"]["outcome"] == "complete"
    assert task["result"]["added"] == 2 and turns == ["industry-news", "industry-news"]
    for endpoint in ("/admin/news", "/v1/news"):
        rows = ok(api.get(endpoint))["items"]
        assert [a["publication_display"] for a in rows] == [
            first["published_on"],
            second["published_on"],
        ]
        assert all(r["published_at"] is None for r in rows)


def test_news_only_saves_pictures_from_that_page_and_never_redownloads_the_article(monkeypatch):
    original = "https://press.example/media/real.jpg"
    foreign = "https://other.example/pic.jpg"
    page = "https://press.example/2026/story"
    row = article(4, delivery="final", url=page, image_urls=[foreign, "../media/real.jpg"])
    raw = pi.Report(
        {"items": [row]},
        pages={
            page: '<main>original <img src="../media/real.jpg"></main>',
            URL: f'<img src="{foreign}">',
        },
    )
    report = bulletin.bind(raw, {})
    requests = []

    def fetch(url):
        requests.append(url)
        return (media.ASSETS / "inspection.webp").read_bytes()

    monkeypatch.setattr(resources, "fetch", fetch)
    catalog = bulletin.prepare_news({}, report, raw, {})
    assert len(list(resources.illustration(report.items[0], catalog))) == 1
    assert requests == [original]


def test_unbranded_catalogue_is_not_assigned_a_manufacturer(api):
    ok(api.post("/admin/products", json={"name": "Future product", "series": "New line"}))
    for path in ["/v1/products", "/admin/products"]:
        assert ok(api.get(path, params={"q": "NVIDIA Future"}))["total"] == 0
        assert ok(api.get(path, params={"q": "Future product"}))["total"] == 1


def test_original_metadata_and_both_ends_of_a_range_reach_the_reviewer():
    page = (
        '<html><head><meta content="12500.00"/></head><body>Heading '
        + "x" * 5000
        + " 15500.00</body></html>"
    )
    excerpt = source_review.source_text(page, "12500.00", "15500.00")
    assert "Heading" in excerpt and "12500.00" in excerpt and "15500.00" in excerpt


def test_independent_review_receives_original_machine_readable_terms():
    page = (
        '<html><head><script type="application/ld+json">'
        '{"offers":{"shippingDetails":{"shippingDestination":{"addressCountry":"CA"}}}}'
        "</script></head><body>125.50 Delivery information loading...</body></html>"
    )
    excerpt = source_review.source_text(page, "125.50")
    assert '"addressCountry":"CA"' in excerpt and "Delivery information loading" in excerpt


def test_only_pi_decides_how_a_price_can_be_used(api, monkeypatch):
    enable(api)
    raw = offer("87.50", "USD")
    raw.payload["delivery"] = "draft"
    raw.payload["quote"]["availability"] = "sold out"
    turns = []

    def collect(skill, context):
        turns.append(context)
        return raw

    def assess(packet):
        assert packet["records"][0]["source_text"] == raw.pages[URL]
        assert packet["records"][0]["offer"]["availability"] == "sold out"
        choice = {
            "region_id": "EUROPE",
            "reason": "decision from Pi",
            "source_role": "publisher",
            "placement": "sample" if len(turns) == 1 else "quote",
            "request_followup": len(turns) == 1,
        }
        return pi.Report({"decisions": [choice]}, elapsed_ms=12)

    monkeypatch.setattr(pi, "run", collect)
    monkeypatch.setattr(pi, "review", assess)
    job = ok(api.post("/admin/market-runs", json={"sku": "l4", "region": "EUROPE"}))["job_id"]
    assert worker.once()
    pending = ok(api.get("/admin/runs/" + job))
    assert pending["state"] == "queued" and pending["result"]["sample"]["basis"] == "decision from Pi"
    assert ok(api.get("/v1/products/l4/references"))[2]["reference_usd"] is None
    assert worker.once() and not worker.claim()
    assert turns[1]["previous_links"] == [URL] and turns[1]["review_feedback"] == "decision from Pi"
    assert "87.50" not in str(turns[1])
    result = ok(api.get("/admin/runs/" + job))["result"]
    assert result["review"]["decisions"][0]["placement"] == "quote"
    assert result["prior_attempt"]["review"]["decisions"][0]["placement"] == "sample"
    for endpoint in ["/v1", "/admin"]:
        row = ok(api.get(endpoint + "/products/l4/references"))[2]
        assert (row["reference_usd"], row["source_role"], row["availability"]) == (
            "87.50",
            "publisher",
            "sold out",
        )


def test_partial_review_keeps_the_other_regions(monkeypatch):
    raw = offer("152")
    raw.payload["delivery"] = "draft"
    raw.payload = {
        "sku": "new",
        "regions": [{"region_id": k, **raw.payload} for k in ("a", "b", "c")]
        + [{"region_id": "d", "status": "missing", "reason": "no price"}],
    }

    def check(packet):
        assert {item["region_id"] for item in packet["records"]} == {"a", "b", "c"}
        return pi.Report(
            {
                "decisions": [
                    {
                        "region_id": k,
                        "placement": action,
                        "reason": "Pi",
                        "source_role": "original",
                        "request_followup": False,
                    }
                    for k, action in [("a", "quote"), ("b", "candidate")]
                ]
            }
        )

    monkeypatch.setattr(pi, "run", lambda *a: raw)
    monkeypatch.setattr(pi, "review", check)
    contexts = [{"product": {"sku": "new"}, "region_id": k} for k in ("a", "b", "c", "d")]
    answers, receipt = market.price_batch(contexts)
    assert answers["a"].quote.merchant == "test"
    assert answers["b"].status == "missing" and answers["b"].candidates[0].url == URL
    assert answers["c"].quote.amount == 152 and receipt.review["pending"] == ["c"]
    assert answers["d"].reason == "no price"


def test_explicit_news_cursor_survives_inconsistent_checkpoint(api, monkeypatch):
    first = article(8, delivery="final")
    monkeypatch.setenv("PI_CORRECTIONS", "0")

    def scan(skill, context):
        if context["window"]["mode"] == "resume":
            assert context["continuation"].strip() == "next release list"
            return pi.Report({"items": [], "more": False}, pages={first["url"]: "original"})
        return pi.Report(
            {"items": [first], "more": False, "continuation": "next release list"},
            pages={first["url"]: "original"},
        )

    monkeypatch.setattr(pi, "run", scan)
    ident = ok(api.post("/admin/news-runs", json={"source_id": "industry"}))["job_id"]
    assert worker.once()
    assert ok(api.get("/admin/runs/" + ident))["result"]["outcome"] == "partial"
    retry = ok(api.post(f"/admin/runs/{ident}/retry"))["job_id"]
    assert worker.once()
    assert ok(api.get("/admin/runs/" + retry))["result"]["outcome"] == "complete"
    assert ok(api.get("/v1/news"))["total"] == 1


def test_requested_review_timeout_keeps_draft_out_of_public_prices(api, monkeypatch):
    enable(api)
    job = ok(api.post("/admin/market-runs", json={"sku": "l4", "region": "EUROPE"}))["job_id"]

    def fail(_):
        raise pi.ResearchError("agent_timeout")

    monkeypatch.setattr(pi, "review", fail)
    draft = offer("148.70")
    draft.payload["delivery"] = "draft"
    monkeypatch.setattr(pi, "run", lambda *args: draft)
    assert worker.once() and not worker.claim()
    task = ok(api.get("/admin/runs/" + job))
    assert task["state"] == "done" and task["result"]["outcome"] == "partial"
    assert task["result"]["review"] == {"error": "agent_timeout", "pending": ["EUROPE"]}
    assert task["result"]["status"] == "review_pending"
    assert task["result"]["draft"]["quote"]["amount"] == "148.70"
    assert ok(api.get("/v1/products/l4/references"))[2]["reference_usd"] is None
    assert ok(api.post("/admin/runs/" + job + "/retry"))["job_id"] != job


def test_reviewer_can_confirm_primary_sold_out_offer_from_supplement(monkeypatch):
    receipt = offer("148.70")
    receipt.payload = {
        "delivery": "draft",
        "status": "missing",
        "reason": "stock",
        "sample": {**receipt.payload["quote"], "basis": "pre-order", "availability": "pre-order"},
    }
    monkeypatch.setattr(pi, "run", lambda *a: receipt)

    def decide(packet):
        assert packet["records"][0]["offer"]["basis"] == "pre-order"
        return pi.Report(
            {
                "decisions": [
                    {
                        "region_id": "R",
                        "placement": "quote",
                        "source_role": "direct seller",
                        "reason": "original item page",
                        "request_followup": False,
                    }
                ]
            }
        )

    monkeypatch.setattr(pi, "review", decide)
    result, _ = market.collect({"region_id": "R"})
    assert (
        result.status == "quoted"
        and result.sample is None
        and result.quote.source_role == "direct seller"
    )
    assert result.quote.availability == "pre-order"


def test_empty_scan_resumes_only_pi_requested_links_with_same_time_range(api, monkeypatch):
    past = article(33, published_on=str(today() - timedelta(days=61)))
    current = article(42, published_on=str(today()))
    walks = []

    def run(skill, context, timeout=None):
        if timeout:
            raise pi.ResearchError("agent_timeout")
        walks.append(context)
        if len(walks) == 1:
            return pi.Report(
                {"items": [past], "more": True, "continuation": "official source, next page"},
                pages={past["url"]: "original"},
            )
        assert context["window"]["mode"] == "resume"
        assert context["window"]["until"] == walks[0]["window"]["until"]
        assert context["excluded"][0]["url"] == past["url"]
        assert context["continuation"].strip() == "official source, next page"
        return pi.Report({"items": [current], "more": False}, pages={current["url"]: "original"})

    monkeypatch.setattr(pi, "run", run)
    job = ok(api.post("/admin/news-runs", json={"source_id": "industry", "backfill_days": 7}))["job_id"]
    assert worker.once()
    queued = ok(api.get("/admin/runs/" + job))
    assert queued["state"] == "queued" and not queued["finished"]
    assert worker.once() and not worker.claim()
    completed = ok(api.get("/admin/runs/" + job))
    assert completed["state"] == "done" and completed["attempts"] == 2
    assert completed["result"]["prior_attempt"]["excluded_count"] == 1
    assert ok(api.get("/v1/news"))["items"][0]["title"] == current["title"]


def test_resume_lost_turn_after_failed_page_fetch_without_inventing_an_empty_result(monkeypatch):
    first = {"tool": "fetch_content", "error": True, "failed_urls": [URL]}
    page = article(1)
    attempts = []

    def run(skill, context, timeout=None):
        attempts.append(events._session.get())
        if not timeout:
            raise pi.ResearchError("provider_error", [first])
        assert context["correction"]["validation_error"] == "provider_error"
        assert 0 < timeout <= pi.time_budget()
        return pi.Report(
            {"items": [page], "more": False},
            calls=[{"tool": "source_check"}],
            pages={page["url"]: "original"},
        )

    monkeypatch.setattr(pi, "run", run)
    result, receipt = bulletin.collect({})
    assert len(attempts) == 2 and attempts[0] is attempts[1] and attempts[0] is not None
    assert receipt.calls == [first, {"tool": "source_check"}]
    assert len(result.items) == 1 and result.items[0].url == page["url"]


@pytest.mark.parametrize("batch", [True, False])
def test_an_agent_patch_preserves_or_explicitly_removes_its_own_source_link(batch):
    link = {"merchant": "issuer", "url": URL, "evidence": "asked"}
    scope = {"product": {"sku": "new"}, "region_id": "A"}
    raw = pi.Report({}, pages={URL: "asked for a quote"})

    def submit(**fields):
        record = {"region_id": "A", "status": "missing", "reason": "contact supplier", **fields}
        raw.submissions.append({"sku": "new", "regions": [record]} if batch else record)
        if batch:
            return market.regional_results(raw, {**scope, "regions": [scope]})["A"]
        return market.bind(raw, scope)

    assert submit(listing=link).listing.url == URL
    assert submit(reason="corrected note").listing.url == URL
    assert submit(listing=None).listing is None


@pytest.mark.parametrize("interrupted", [False, True])
@pytest.mark.parametrize("transport_lost", [False, True])
def test_pi_can_request_immediate_news_continuation_after_saving_articles(
    api, monkeypatch, interrupted, transport_lost
):
    first, second = [article(n, published_on=str(today())) for n in (17, 23)]
    windows = []

    def run(skill, context, timeout=None):
        if timeout:
            raise pi.ResearchError("agent_timeout")
        windows.append(context["window"])
        if len(windows) == 1:
            return pi.Report(
                {
                    "items": [first],
                    "more": True,
                    "request_followup": not transport_lost,
                    "continuation": "source page 2",
                },
                pages={first["url"]: "original"},
                interrupted=transport_lost,
            )
        assert context["continuation"].strip() == "source page 2"
        assert any(row["url"] == first["url"] for row in context["known_articles"])
        if interrupted:
            raise pi.ResearchError("provider_error")
        return pi.Report({"items": [second], "more": False}, pages={second["url"]: "original"})

    monkeypatch.setattr(pi, "run", run)
    ident = ok(api.post("/admin/news-runs", json={"source_id": "industry", "backfill_days": 7}))[
        "job_id"
    ]
    assert worker.once()
    first_pass = ok(api.get("/admin/runs/" + ident))
    assert first_pass["state"] == "queued" and first_pass["result"]["added"] == 1
    assert ok(api.get("/v1/news"))["total"] == 1
    assert worker.once() and not worker.claim()
    done = ok(api.get("/admin/runs/" + ident))
    data = done["result"]
    assert done["state"] == "done" and windows[1]["until"] == windows[0]["until"]
    assert data["outcome"] == ("partial" if interrupted else "complete")
    assert (
        data["added"]
        == len(data["article_ids"])
        == data["accepted"]
        == len(data["items"])
        == (1 if interrupted else 2)
    )
    assert {item["url"] for item in data["items"]} <= set(data["read_urls"])
    assert ok(api.get("/v1/news"))["total"] == data["added"]


def test_health_checks_use_the_news_fallback_and_not_unrelated_assets(api, monkeypatch):
    from app.domain import news_card

    assert api.get(news_card.DEFAULT).headers["content-type"] == "image/webp"
    monkeypatch.setattr(news_card, "DEFAULT", "/assets/missing.webp")
    res = api.get("/health/ready")
    assert res.status_code == 503 and res.json()["detail"] == "missing_default_image"


def test_on_demand_keeps_original_until_explicit_fx_lookup(api, monkeypatch):
    enable(api)
    request = {"sku": "l4", "region": "EUROPE"}

    def run(skill, context):
        return fixing() if skill == rates.SKILL else offer("100", "EUR")

    monkeypatch.setattr(pi, "run", run)
    before = ok(api.get("/admin/market-rules"))
    for preview in [True, False]:
        ident = ok(api.post("/admin/market-runs", json={**request, "preview": preview}))["job_id"]
        batch = worker.claim_batch()
        assert str(batch[0]["id"]) == ident
        worker.process_on_demand(batch)
        if preview:
            assert worker.claim_batch() == []
    assert not worker.claim_batch()
    original = ok(api.get("/v1/products/l4/references"))[2]
    assert (original["original_amount"], original["original_currency"]) == ("100.00", "EUR")
    ident = ok(api.post("/admin/fx-runs", json={}))["job_id"]
    requested = worker.claim_batch()
    assert len(requested) == 1 and str(requested[0]["id"]) == ident
    worker.process_on_demand(requested)
    assert not worker.claim_batch()
    assert before == ok(api.get("/admin/market-rules"))
    row = ok(api.get("/v1/products/l4/references"))[2]
    assert (row["reference_usd"], row["reference_cny"]) == ("110.00", "770.00")


def test_pi_keeps_its_independent_inquiry_link_after_review(monkeypatch):
    raw = offer("123")
    raw.payload["delivery"] = "draft"
    inquiry = URL + "/official"
    raw.pages[inquiry] = "Request a quotation"
    raw.payload["listing"] = {"merchant": "issuer", "url": inquiry}
    monkeypatch.setattr(pi, "run", lambda *a: raw)
    monkeypatch.setattr(
        pi,
        "review",
        lambda *a: pi.Report(
            {
                "decisions": [
                    {
                        "region_id": "R",
                        "placement": "candidate",
                        "source_role": "catalogue",
                        "reason": "different package",
                        "request_followup": False,
                    }
                ]
            }
        ),
    )
    selected, _ = market.collect({"region_id": "R"})
    assert not selected.quote and selected.listing.url == inquiry


def test_pi_can_link_sales_terms_to_its_offer_without_attaching_unread_links(monkeypatch):
    raw = offer("230")
    raw.payload["delivery"] = "draft"
    terms = URL + "/terms"
    raw.pages[terms] = "Terms of sale of the shop read by Pi."
    raw.pages[URL + "/other"] = "Another company"
    raw.payload["quote"]["supporting_urls"] = [terms, terms, URL + "/unread"]
    monkeypatch.setattr(pi, "run", lambda *a: raw)

    def review(packet):
        assert packet["records"][0]["supporting_pages"] == [
            {"url": terms, "source_text": raw.pages[terms]}
        ]
        return pi.Report(
            {
                "decisions": [
                    {
                        "region_id": "AREA",
                        "placement": "quote",
                        "source_role": "shop",
                        "reason": "terms verified",
                        "request_followup": False,
                    }
                ]
            }
        )

    monkeypatch.setattr(pi, "review", review)
    result, _ = market.collect({"region_id": "AREA"})
    assert result.quote.supporting_urls == [terms] and result.reason == "terms verified"


def test_queue_only_never_runs_scheduled_scans(monkeypatch):
    class Idle(Exception):
        pass

    def empty():
        raise Idle()

    monkeypatch.setattr(worker, "claim_batch", empty)
    monkeypatch.setattr(worker, "tick", lambda: pytest.fail("timer triggered"))
    monkeypatch.setattr(worker, "heartbeat", lambda ident, queue_only: queue_only)
    with pytest.raises(Idle):
        worker.serve(1, queue_only=True)


def test_meter_counts_pi_turns_for_a_shared_batch_once(api, monkeypatch):
    enable(api)
    for region in ("NORTH_AMERICA", "EUROPE"):
        ok(api.post("/admin/market-runs", json={"sku": "l4", "region": region}))
    batch = worker.claim_batch()
    assert len(batch) == 2

    def send(name, tokens):
        stream = events.EventStream(name)
        stream.consume(
            json.dumps(
                {
                    "type": "message_end",
                    "message": {
                        "role": "assistant",
                        "usage": tokens,
                        "content": [],
                        "stopReason": "stop",
                    },
                }
            )
        )

    def model(skill, context, timeout=None):
        send(
            skill,
            {
                "input": 100,
                "cacheRead": 40,
                "cacheWrite": 10,
                "output": 25,
                "reasoning": 12,
                "totalTokens": 175,
            },
        )
        send(skill, {})
        receipt = offer("22.00")
        receipt.payload["delivery"] = "draft"
        receipt.payload = {
            "sku": "l4",
            "regions": [{**receipt.payload, "region_id": r["target"]} for r in batch],
        }
        return receipt

    def review(_):
        send("review", {"input": 10, "output": 5})

    monkeypatch.setattr(pi, "run", model)
    monkeypatch.setattr(pi, "review", review)
    worker.process_batch(batch)
    records = [ok(api.get("/admin/runs/" + str(j["id"]))) for j in batch]
    meters = [r["result"]["usage"] for r in records]
    assert meters[0]["id"] == meters[1]["id"]
    assert usage.current() is None
    with db() as conn:
        summary = usage.daily(conn, today())
    assert summary["metered_groups"] == 1
    assert summary["usage"] == {
        "calls": 3,
        "reported_calls": 2,
        "input": 110,
        "output": 30,
        "cache_read": 40,
        "cache_write": 10,
        "total": 190,
    }
    assert summary["by_skill"]["review"]["total"] == 15


def test_correction_points_pi_to_the_incomplete_quote_in_the_same_session(monkeypatch):
    seen = []

    def model(skill, context, timeout=None):
        seen.append(events._session.get())
        r = offer("24.80")
        if len(seen) == 1:
            del r.payload["quote"]
        else:
            assert context["correction"]["fields"][0]["loc"] == ["quote"]
        return r

    monkeypatch.setattr(pi, "run", model)
    result, _ = market.collect({"region_id": "new"})
    assert str(result.quote.amount) == "24.80"
    assert len(seen) == 2 and seen[0] is seen[1]


def test_compact_tool_schema_retains_property_names_and_types():
    scheme = {
        "type": "object",
        "title": "Record",
        "properties": {
            "title": {"title": "Title", "type": "string", "default": None},
            "active": {"type": "boolean", "default": False},
        },
    }
    assert pi.tool_schema(scheme) == {
        "type": "object",
        "properties": {"title": {"type": "string"}, "active": {"type": "boolean", "default": False}},
    }
