"""Shared transactional queue used by the API and the worker."""

from datetime import timedelta

from fastapi import HTTPException

from app.agents import usage
from app.domain import fx
from app.storage.db import db, get, lock, many, one, today

HEARTBEAT_SECONDS = 5


def can_continue(job):
    return job["attempts"] <= usage.max_followups() and usage.remaining() != 0


def interval(entry):
    """Allow a worker turn before expiry without accelerating deliberate gaps."""
    minutes = entry["interval_minutes"]
    if "valid_hours" in entry:
        lifetime = entry["valid_hours"] * 60
        if minutes <= lifetime:
            minutes = min(minutes, lifetime - min(usage.refresh_lead(), lifetime // 2))
    return timedelta(minutes=minutes)


def heartbeat(worker_id, queue_only):
    with db() as conn:
        controls = get(conn, "SELECT * FROM collection_settings WHERE id")
        manual = queue_only or not controls["scheduler_enabled"]
        conn.execute(
            """INSERT INTO worker_heartbeat(worker_id,queue_only,token_budget,max_followups,refresh_lead_minutes)
          VALUES(%s,%s,%s,%s,%s) ON CONFLICT(worker_id) DO UPDATE SET last_seen=clock_timestamp(),
          queue_only=excluded.queue_only,token_budget=excluded.token_budget""",
            (
                worker_id,
                manual,
                usage.token_budget(controls["token_budget"]),
                usage.max_followups(),
                usage.refresh_lead(),
            ),
        )
        conn.execute("DELETE FROM worker_heartbeat WHERE last_seen < now()-interval '1 day'")
        return manual


def health(conn):
    """Live runtime state. Reading this endpoint never enqueues work."""
    workers = many(
        conn,
        """SELECT queue_only,last_seen,token_budget,max_followups,refresh_lead_minutes
        FROM worker_heartbeat WHERE last_seen >= now() - %s ORDER BY last_seen DESC""",
        (timedelta(seconds=6 * HEARTBEAT_SECONDS),),
    )
    schedules = any(not worker["queue_only"] for worker in workers)
    counts = one(
        conn,
        """SELECT count(*) FILTER (WHERE state='queued') AS queued,
        count(*) FILTER (WHERE state='running') AS running FROM run
        WHERE state IN ('queued','running')""",
    )
    rules = many(
        conn,
        """SELECT region,due<=now() AS overdue,interval_minutes>valid_hours*60 AS gap
        FROM market_rule WHERE enabled AND NOT archived AND instruction<>'' ORDER BY sort,region""",
    )
    return {
        **counts,
        "mode": "scheduled" if schedules else "queue_only" if workers else "offline",
        "workers": workers,
        "overdue_regions": [r["region"] for r in rules if r["overdue"]],
        "interval_exceeds_validity": [r["region"] for r in rules if r["gap"]],
        "overdue_sources": one(
            conn, "SELECT count(*) AS total FROM news_source WHERE enabled AND due<=now()"
        )["total"],
        "fx_due": one(conn, "SELECT enabled AND due<=now() AS overdue FROM fx_schedule WHERE id")[
            "overdue"
        ],
    }


def cancel_active(conn, kind, target=None):
    """With the changed configuration locked, discard its in-flight leases."""
    conn.execute(
        """UPDATE run SET state='cancelled',finished=clock_timestamp(),lease=NULL,deadline=NULL,
                    result='{"reason":"configuration_changed"}'
                    WHERE kind=%s AND (%s::text IS NULL OR target=%s)
                    AND state IN ('queued','running')""",
        (kind, target, target),
    )


def enqueue(
    conn,
    kind,
    target,
    version,
    sku,
    preview,
    prompt_version,
    draft,
    backfill_days=None,
    model_revision=1,
    retry_of=None,
):
    args = (kind, target, version, sku, preview, prompt_version, draft)
    row = one(
        conn,
        """INSERT INTO run(kind,target,version,sku,preview,prompt_version,prompt_override,
        news_backfill_days,model_revision,news_retry_of) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        ON CONFLICT DO NOTHING RETURNING id""",
        (*args, backfill_days, model_revision, retry_of),
    )
    if not row:
        row = get(
            conn,
            """SELECT id FROM run WHERE kind=%s AND target=%s AND version=%s
          AND sku IS NOT DISTINCT FROM %s AND preview=%s AND prompt_version=%s
          AND prompt_override IS NOT DISTINCT FROM %s AND state IN ('queued','running')
          AND news_backfill_days IS NOT DISTINCT FROM %s AND news_retry_of IS NOT DISTINCT FROM %s""",
            (*args, backfill_days, retry_of),
        )
    return row["id"]


def schedule(
    conn,
    kind,
    target=None,
    sku=None,
    preview=False,
    due_only=False,
    draft=None,
    backfill_days=None,
    retry_of=None,
):
    lock(conn, "scheduler")
    version = get(conn, "SELECT version FROM agent_prompt WHERE kind=%s", (kind,))["version"]
    if kind == "fx":
        entry = get(conn, "SELECT *,due<=now() AS ready FROM fx_schedule WHERE id FOR UPDATE")
        if due_only and not (entry["enabled"] and entry["ready"]):
            return {"job_id": None, "job_ids": []}
        day = today()
        # Supplemental conversions have their own identity, so they never
        # coalesce with a normal USD/CNY run or move the daily timer.
        currency = (target or "").partition("/")[2]
        key_day = day.isoformat() + ("/" + currency if currency else "")
        ident = enqueue(conn, kind, key_day, entry["version"], None, preview, version, draft)
        if due_only:
            conn.execute(
                """UPDATE fx_schedule SET due=%s,
                misses=CASE WHEN (due AT TIME ZONE 'Asia/Shanghai')::date < %s THEN 0 ELSE misses END WHERE id""",
                (fx.at(day + timedelta(days=1), entry["at_local"]), day),
            )
        return {"job_id": ident, "job_ids": [ident]}
    if kind == "market":
        if target:
            get(conn, "SELECT region FROM market_rule WHERE region=%s AND NOT archived", (target,))
        entries = many(
            conn,
            "SELECT *,region AS target FROM market_rule WHERE enabled AND NOT archived AND instruction<>'' ORDER BY region FOR UPDATE",
        )
        products = many(
            conn,
            """SELECT sku,model_revision FROM product
            WHERE active AND (%s::text IS NULL OR sku=%s) ORDER BY seq FOR SHARE""",
            (sku, sku),
        )
        if sku and not products:
            raise HTTPException(404, "unknown_or_inactive_product")
    else:
        entries = many(
            conn, "SELECT *,id AS target FROM news_source WHERE enabled ORDER BY id FOR UPDATE"
        )
        products = [{"sku": None, "model_revision": 1}]
    ids = []
    instant = get(conn, "SELECT now() AS instant")["instant"]
    for entry in entries:
        if target and entry["target"] != target or due_only and entry["due"] > instant:
            continue
        for product in products:
            ids.append(
                enqueue(
                    conn,
                    kind,
                    entry["target"],
                    entry["version"],
                    product["sku"],
                    preview,
                    version,
                    draft,
                    backfill_days,
                    product["model_revision"],
                    retry_of,
                )
            )
        if due_only:
            table, primary = ("market_rule", "region") if kind == "market" else ("news_source", "id")
            conn.execute(
                f"UPDATE {table} SET due=now()+%s WHERE {primary}=%s",
                (interval(entry), entry["target"]),
            )
    if not ids and not due_only:
        raise HTTPException(409, "no_enabled_target_or_rule")
    return {"job_id": ids[0] if ids else None, "job_ids": ids}


def tick():
    with db() as conn:
        lock(conn, "scheduler")
        if not get(conn, "SELECT scheduler_enabled FROM collection_settings WHERE id")[
            "scheduler_enabled"
        ]:
            return
        for kind in ("fx", "market", "news"):
            schedule(conn, kind, due_only=True)
        ensure_market_rates(conn)


def ensure_market_rates(conn):
    """One shared FX lookup for a new collection, independent of the daily timer."""
    lock(conn, "scheduler")
    day = today()
    # A daily publication can supply several currencies. Wait for an existing lookup
    # before enqueuing individual currencies, including when the owner locked USD/CNY.
    if one(
        conn,
        """SELECT 1 FROM run WHERE kind='fx' AND NOT preview AND target=%s
           AND state IN ('queued','running') LIMIT 1""",
        (day.isoformat(),),
    ):
        return
    if fx.adopted(conn, day)["rate"]:
        # Never query the whole table just because a usable rate was entered manually.
        for currency in fx.missing_currencies(conn, day):
            schedule(conn, "fx", target=f"{day}/{currency}")
        return
    if one(
        conn,
        """SELECT 1 FROM run m
           WHERE m.kind='market' AND NOT m.preview AND m.state IN ('queued','running')
             AND NOT EXISTS (
                 SELECT 1 FROM run f WHERE f.kind='fx' AND NOT f.preview AND f.target=%s
                     AND f.finished >= m.created
             ) LIMIT 1""",
        (day.isoformat(),),
    ):
        schedule(conn, "fx")
