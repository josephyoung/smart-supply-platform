import json
from datetime import date, datetime, timedelta

import pytest

from app.agents import bulletin as news_agent
from app.agents import pi, resources
from app.jobs import news_collection, worker
from app.storage.db import today


def article(n, **changes):
    return {
        "title": f"Story {n}",
        "source_name": "Publisher",
        "url": f"https://publisher.example/{n}",
        "summary": "摘要",
        "body": "正文",
        "evidence": "original",
        "publish": True,
        **changes,
    }


def ok(response):
    assert response.is_success, response.text
    return response.json()


def execute(api, source="industry", **options):
    ident = ok(api.post("/admin/news-runs", json={"source_id": source, **options}))["job_id"]
    assert worker.once()
    return ok(api.get("/admin/runs/" + ident))


@pytest.fixture(autouse=True)
def no_image_download(monkeypatch):
    monkeypatch.setattr(resources, "fetch", lambda *args: b"")
    monkeypatch.setattr(resources, "illustration", lambda *args: ())
    monkeypatch.setenv("PI_CORRECTIONS", "1")


def test_news_timer_change_does_not_repeat_a_full_backfill(api, monkeypatch):
    monkeypatch.setattr(
        pi,
        "run",
        lambda *args: pi.Report(
            {"items": [], "more": False}, pages={"https://example.org": "no changes"}
        ),
    )
    assert execute(api)["result"]["window"]["mode"] == "backfill"
    path = "/admin/news-sources/industry"
    ok(api.patch(path, json={"expected_version": 1, "interval_minutes": 75}))
    assert execute(api)["result"]["window"]["mode"] == "incremental"
    ok(api.patch(path, json={"expected_version": 2, "instruction": "新增业务范围"}))
    assert execute(api)["result"]["window"]["mode"] == "backfill"


def test_same_original_can_gain_precision_while_owner_edits_and_visibility_survive(api, monkeypatch):
    day = today() - timedelta(days=2)
    rows = [article(n, published_on=str(day)) for n in [9, 10]]

    def submit(skill, context):
        return pi.Report({"items": rows, "more": False}, pages={row["url"]: "original" for row in rows})

    monkeypatch.setattr(pi, "run", submit)
    first = execute(api, backfill_days=7)["result"]
    first_url, edited_url = [f"/admin/news/{key}" for key in first["article_ids"]]
    initial = ok(api.get(edited_url))
    edited = ok(
        api.patch(edited_url, json={"title": "edited manually", "expected_version": initial["version"]})
    )
    ok(
        api.put(
            edited_url + "/visibility", json={"visible": False, "expected_version": edited["version"]}
        )
    )
    assert execute(api, backfill_days=7)["result"]["duplicates"] == 2
    rows[:] = [
        article(n, published_at=f"{day}T18:12:00Z", publication_note="Publisher datePublished")
        for n in [9, 10]
    ]
    later = execute(api, backfill_days=7)["result"]
    assert later["added"] == 0 and later["duplicates"] == 2
    upgraded = ok(api.get(first_url))
    assert (
        upgraded["published_on"] is None
        and upgraded["publication_display"] == f"{day + timedelta(days=1)} 02:12"
    )
    assert upgraded["publication_note"] == "Publisher datePublished"
    preserved = ok(api.get(edited_url))
    assert preserved["title"] == "edited manually" and not preserved["visible"]
    assert preserved["publication_display"] == str(day) and preserved["published_at"] is None


def test_collection_windows_and_date_precision(api, monkeypatch):
    seen = []
    day = today() - timedelta(days=2)
    articles = [
        article(1, published_at=f"{day}T17:30:00Z"),
        article(2, published_on=str(day), publication_note="仅标注日期"),
        article(3),
        article(4, published_on=str(today())),
    ]

    def model(skill, context):
        seen.append(context)
        return pi.Report({"items": articles}, pages={a["url"]: "original" for a in articles})

    monkeypatch.setattr(pi, "run", model)
    src = ok(
        api.post(
            "/admin/news-sources",
            json={"kind": "search", "name": "A", "instruction": "Backfill", "backfill_days": 17},
        )
    )
    source = src["id"]
    assert execute(api, source, preview=True)["result"]["accepted"] == 4
    assert ok(api.get("/admin/news"))["total"] == 0
    first = execute(api, source)["result"]
    w = first["window"]
    assert w["mode"] == "backfill" and first["added"] == 4
    end = datetime.fromisoformat(w["until"]).date()
    assert date.fromisoformat(w["from"]) == end - timedelta(days=16)
    public = ok(api.get("/v1/news"))["items"]
    assert [r["title"] for r in public] == ["Story 4", "Story 1", "Story 2", "Story 3"]
    assert public[2]["published_at"] is None and public[2]["published_on"] == str(day)
    assert public[3]["published_at"] is None and public[3]["published_on"] is None
    assert "publication_note" not in public[2]
    path = "/admin/news/" + str(public[2]["id"])
    before = ok(api.get(path))
    assert before["publication_note"] == "仅标注日期" and before["collected_at"]
    invalid = {"expected_version": before["version"], "published_at": "2026-03-02T13:00:00+08:00"}
    assert api.patch(path, json={**invalid, "published_on": "2026-03-02"}).status_code == 422
    edited = ok(api.patch(path, json={**invalid, "title": "人工标题"}))
    assert edited["published_on"] is None and edited["publication_note"] is None
    assert edited["collected_at"] == before["collected_at"]
    corrected = ok(
        api.patch(path, json={"expected_version": edited["version"], "published_on": "2026-03-01"})
    )
    assert corrected["published_at"] is None
    forced = execute(api, source, backfill_days=90)["result"]
    assert date.fromisoformat(forced["window"]["from"]) == end - timedelta(days=89)
    normal = execute(api, source)["result"]
    assert (
        normal["window"]["mode"] == "incremental"
        and normal["duplicates"] == 3
        and normal["excluded_count"] == 1
    )
    assert date.fromisoformat(normal["window"]["from"]) == end - timedelta(days=1)
    assert len(seen[-1]["known_articles"]) == 4
    assert ok(api.get(path)) == corrected
    ok(api.patch("/admin/news-sources/" + source, json={"expected_version": 1, "backfill_days": 7}))
    assert execute(api, source)["result"]["window"]["mode"] == "backfill"


def test_repair_in_session_and_resume_partial(api, monkeypatch):
    contexts = []

    def model(skill, context, timeout=None):
        contexts.append(context)
        if "correction" in context:
            assert [row["index"] for row in context["correction"]["issues"]] == [1, 2]
            assert timeout > 0
            return pi.Report(
                {"items": [article(22, repair_index=1)]}, pages={article(22)["url"]: "original"}
            )
        if context["window"]["mode"] == "resume":
            assert context["unresolved"][0]["url"] == article(3)["url"]
            return pi.Report({"items": [article(3)]}, pages={article(3)["url"]: "original"})
        return pi.Report(
            {"items": [article(1), article(2), article(3)]}, pages={article(1)["url"]: "original"}
        )

    monkeypatch.setattr(pi, "run", model)
    run = execute(api)
    r = run["result"]
    assert r["outcome"] == "partial" and r["recovered"] == 1
    assert (r["discovered"], r["accepted"], r["added"], r["omitted_count"]) == (3, 2, 2, 1)
    assert r["omitted"] == [{"index": 2, "reason": "original_evidence_missing"}]
    ident = ok(api.post("/admin/runs/" + run["id"] + "/retry"))["job_id"]
    assert worker.once()
    result = ok(api.get("/admin/runs/" + ident))["result"]
    assert result["window"]["mode"] == "resume" and result["window"]["from"] == r["window"]["from"]
    assert result["outcome"] == "complete" and result["added"] == 1
    assert ok(api.get("/v1/news"))["total"] == 3


def test_unavailable_and_failed_repair_do_not_discard_valid_items(api, monkeypatch):
    def model(skill, context, timeout=None):
        if "correction" in context:
            raise pi.ResearchError("agent_timeout", [])
        if context["window"]["mode"] == "resume":
            raise pi.ResearchError("research_unavailable", [])
        return pi.Report({"items": [article(1), article(2)]}, pages={article(1)["url"]: "original"})

    monkeypatch.setattr(pi, "run", model)
    first = execute(api)
    assert first["result"]["repair_error"] == "agent_timeout" and first["result"]["added"] == 1
    failed = execute(api)
    assert failed["state"] == "failed" and failed["result"]["reason"] == "research_unavailable"
    assert failed["result"]["unresolved"] == first["result"]["unresolved"]
    assert ok(api.get("/v1/news"))["total"] == 1


def test_rss_continues_past_30_and_skips_existing(api, monkeypatch):
    chunks = []
    entries = "".join(
        f"<item><link>{article(i)['url']}</link><title>original</title></item>" for i in range(43)
    )
    monkeypatch.setattr(
        resources,
        "fetch",
        lambda *args: f'<rss version="2.0"><channel>{entries}</channel></rss>'.encode(),
    )

    def model(skill, context):
        chunks.append(len(context["feed"]))
        return pi.Report({"items": [article(url.split("/")[-1]) for url in context["feed"]]})

    monkeypatch.setattr(pi, "run", model)
    src = ok(
        api.post(
            "/admin/news-sources",
            json={"kind": "rss", "name": "Feed", "url": "https://publisher.example/feed"},
        )
    )
    assert execute(api, src["id"])["result"]["added"] == 43
    assert execute(api, src["id"])["result"]["duplicates"] == 43
    assert chunks == [20, 20, 3]


def test_editor_checks_source_time_and_can_exclude_or_defer(api, monkeypatch):
    yesterday = str(today() - timedelta(days=1))
    articles = [
        article(i, delivery="draft", published_at="日期不详", published_on="2026-12-01")
        for i in range(1, 5)
    ]

    def model(skill, context):
        if skill == "industry-news":
            return pi.Report(
                {"items": articles}, pages={a["url"]: f"original {yesterday}" for a in articles}
            )
        assert skill == "news-editor"
        assert context["candidates"][0]["source_text"] == f"original {yesterday}"
        return pi.Report(
            {
                "decisions": [
                    {
                        "index": 0,
                        "action": "include",
                        "reason": "按刊载日期",
                        "published_on": yesterday,
                        "title": "修正标题",
                    },
                    {"index": 1, "action": "exclude", "reason": "与本来源无关"},
                    {"index": 2, "action": "recheck", "reason": "另找原文"},
                    {
                        "index": 3,
                        "action": "include",
                        "reason": "已核实",
                        "published_at": f"{yesterday}T16:10:00+08:00",
                        "publish": False,
                    },
                ],
                "more": True,
                "continuation": "下一页",
            }
        )

    monkeypatch.setattr(pi, "run", model)
    r = execute(api)["result"]
    assert (r["added"], r["omitted_count"], r["excluded_count"]) == (2, 1, 1)
    assert r["excluded"][0]["reason"] == "与本来源无关" and r["unresolved"][0]["reason"] == "另找原文"
    assert r["outcome"] == "partial" and r["continuation"].strip() == "下一页"
    page = ok(api.get("/v1/news"))
    assert page["total"] == 1 and page["items"][0]["title"] == "修正标题"
    assert page["items"][0]["published_on"] == yesterday and page["items"][0]["published_at"] is None


def test_editor_failure_keeps_unverified_material_out_of_public_list(api, monkeypatch):
    def model(skill, context):
        if skill == "news-editor":
            raise pi.ResearchError("provider_error", [])
        return pi.Report(
            {"items": [article(1, delivery="draft")]}, pages={article(1)["url"]: "original"}
        )

    monkeypatch.setattr(pi, "run", model)
    run = execute(api)
    assert run["state"] == "failed" and run["result"]["unresolved"][0]["reason"] == "provider_error"
    assert ok(api.get("/v1/news"))["total"] == 0


def test_editor_omitted_date_differs_from_explicit_unknown(monkeypatch):
    from app.agents import news_editor, news_images

    report = news_agent.SourcedBulletin(items=[article(i, published_on="2026-12-15") for i in range(2)])

    def edit(skill, context):
        schema = context["response_schema"]["$defs"]["Decision"]
        assert {"published_at", "published_on"} <= set(schema["required"])
        return pi.Report(
            {
                "decisions": [
                    {"index": 0, "action": "include", "reason": "刊载日期与初稿一致"},
                    {
                        "index": 1,
                        "action": "include",
                        "reason": "只有事件时间",
                        "published_at": None,
                        "published_on": None,
                    },
                ],
                "more": False,
            }
        )

    monkeypatch.setattr(pi, "run", edit)
    news_editor.review({}, report, pi.Report({}), news_images.Catalog())
    assert [item.published_on for item in report.items] == ["2026-12-15", None]


def test_pending_links_require_an_explicit_resolution():
    pending = [{"url": article(1)["url"]}, {"url": article(2)["url"]}]
    report = news_agent.bind_news(
        {"items": [], "resolved": [{**pending[0], "reason": "已由官方同稿覆盖"}]},
        pi.Report({}),
        {"unresolved": pending},
    )
    data = report.model_dump(mode="json")
    news_collection.retain_pending(data, pending)
    assert data["more"] and data["unresolved"] == [pending[1]]
    assert data["resolved"][0]["url"] == pending[0]["url"]


def test_window_matches_beijing_midnight_and_exact_end():
    drafts = [
        article(1, published_at="2026-11-21T16:00:00Z"),
        article(2, published_on="2026-11-21"),
        article(3, published_at="2026-12-21T14:00:01Z"),
        article(4, published_at="2026-12-21T14:00:00Z"),
        article(5, published_on="2026-12-21"),
        article(6),
    ]
    report = news_agent.SourcedBulletin(items=drafts)
    news_collection.apply_window(report, {"from": "2026-11-22", "until": "2026-12-21T22:00:00+08:00"})
    assert [item.title for item in report.items] == ["Story 1", "Story 4", "Story 5", "Story 6"]
    assert [row["url"] for row in report.excluded] == [article(2)["url"], article(3)["url"]]


def test_partial_tool_delivery_keeps_all_submitted_articles():
    events = []
    for i, items in enumerate(([article(1), article(2)], [article(2, title="updated"), article(3)])):
        events.extend(
            [
                {
                    "type": "tool_execution_start",
                    "toolCallId": str(i),
                    "args": {"items": items, "more": not i},
                },
                {
                    "type": "tool_execution_end",
                    "toolCallId": str(i),
                    "toolName": "submit_result",
                    "result": {"details": {"submitted": True}},
                },
            ]
        )
    stream = "\n".join(json.dumps(event) for event in events)
    decoded = pi.decode(stream, 50)
    assert [a["title"] for a in decoded.records("items", "url")] == ["Story 1", "updated", "Story 3"]
    assert not decoded.payload["more"]
    partial = pi.decode(stream + '\n{"type":', 50, partial=True)
    assert partial.interrupted and len(partial.records("items", "url")) == 3


def test_pi_final_news_reaches_both_apis_with_original_precision(api, monkeypatch):
    day = today() - timedelta(days=3)
    local_day = day + timedelta(days=1)
    rows = [
        article(1, delivery="final", published_at=f"{day}T18:30:00Z"),
        article(2, delivery="final", published_on=str(day)),
        article(3, delivery="final"),
    ]
    calls = []

    def model(skill, context):
        calls.append(skill)
        assert skill == "industry-news"
        return pi.Report({"items": rows}, pages={r["url"]: "original" for r in rows})

    monkeypatch.setattr(pi, "run", model)
    run = execute(api)
    assert run["state"] == "done" and calls == ["industry-news"]
    expected = [f"{local_day} 02:30", str(day), None]
    assert [r["publication_display"] for r in run["result"]["items"]] == expected
    for root in ["/admin/news", "/v1/news"]:
        entries = ok(api.get(root))["items"]
        assert [r["publication_display"] for r in entries] == expected
        for row in entries:
            detail = ok(api.get(f"{root}/{row['id']}"))
            assert detail["publication_display"] == row["publication_display"]
            assert detail["url"] == row["url"]
            assert detail["body_image"] in detail["markdown"]
    assert entries[1]["published_at"] is None
    assert entries[2]["published_at"] is entries[2]["published_on"] is None


def test_pi_only_requests_an_editor_for_its_draft(api, monkeypatch):
    final, draft = article(1, delivery="final"), article(2, delivery="draft")

    def model(skill, context):
        if skill == "news-editor":
            assert [c["draft"]["url"] for c in context["candidates"]] == [draft["url"]]
            raise pi.ResearchError("provider_error")
        return pi.Report(
            {"items": [final, draft]}, pages={r["url"]: "original" for r in [final, draft]}
        )

    monkeypatch.setattr(pi, "run", model)
    run = execute(api)
    assert run["result"]["outcome"] == "partial" and run["result"]["added"] == 1
    assert run["result"]["unresolved"][0]["url"] == draft["url"]
    assert [r["url"] for r in ok(api.get("/v1/news"))["items"]] == [final["url"]]


def test_later_automatic_timestamp_fills_a_gap_but_never_replaces_manual_edits(api, monkeypatch):
    entries = [article(i, delivery="final") for i in (1, 2)]
    monkeypatch.setattr(
        pi,
        "run",
        lambda *a: pi.Report({"items": entries}, pages={entry["url"]: "original" for entry in entries}),
    )
    ids = execute(api)["result"]["article_ids"]
    path = "/admin/news/" + str(ids[1])
    edited = ok(
        api.patch(path, json={"expected_version": 1, "title": "人工保留", "published_at": None})
    )
    for row in entries:
        row["published_on"] = str(today())
    result = execute(api)["result"]
    assert result["added"] == 0 and result["duplicates"] == 2
    assert ok(api.get("/admin/news/" + str(ids[0])))["published_on"] == str(today())
    assert ok(api.get(path)) == edited


def test_bad_time_does_not_block_a_valid_sibling_or_get_a_guessed_timezone(api, monkeypatch):
    monkeypatch.setenv("PI_CORRECTIONS", "0")
    entries = [
        article(1, delivery="final", published_at=f"{today()}T09:00:00"),
        article(2, delivery="final", published_on=str(today())),
    ]
    monkeypatch.setattr(
        pi,
        "run",
        lambda *a: pi.Report({"items": entries}, pages={entry["url"]: "original" for entry in entries}),
    )
    run = execute(api)
    assert run["result"]["added"] == 1 and run["result"]["outcome"] == "partial"
    assert run["result"]["unresolved"][0]["url"] == entries[0]["url"]


def test_editor_receives_metadata_and_feed_without_choosing_date_in_code(monkeypatch):
    from app.agents import news_images

    item = article(5)
    raw = pi.Report({}, pages={item["url"]: "article"})
    report = news_agent.SourcedBulletin(items=[item])
    html = b"""<html><head><meta property="article:published_time" content="2026-12-02T10:30:00Z">
    <script type="application/ld+json">{"@type":"NewsArticle","datePublished":"2026-12-02",
    "dateModified":"2026-12-20"}</script></head><body></body></html>"""
    feed = {item["url"]: {"published": "Wed, 02 Dec 2026 10:30:00 GMT"}}
    raw.record(item["url"], html.decode())
    catalog = news_images.catalog(report.items, feed, raw)
    info = catalog.dates[item["url"]]
    assert [r["field"] for r in info] == ["feed.published", "article:published_time", "datePublished"]
    assert report.items[0].published_at is report.items[0].published_on is None
