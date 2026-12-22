"""Lease tasks by SKU, committing each region independently. Never hold a database transaction while calling Pi."""

import argparse
import logging
import os
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from datetime import timedelta

import httpx
import psycopg
from fastapi import HTTPException

from app.agents import pi, research
from app.api.tasks import schedule
from app.domain import fx
from app.domain.prices import AREAS, adopted
from app.jobs import news_collection
from app.storage.db import as_json, db, lock, many, one, today

SKILL = {"fx": "fx-rate", "market": "gpu-reference-price", "news": "industry-news"}


def claim_batch(*, combine=True):
    with db() as conn:
        # Group only fresh jobs. Retries and expired leases run independently.
        lock(conn, "supply-claim")
        return many(
            conn,
            """WITH first AS (
                SELECT * FROM run WHERE kind IN ('market','news','fx') AND
                  (state='queued' OR (state='running' AND deadline<now()))
                ORDER BY (state='running') DESC,(kind='fx' AND NOT preview) DESC,created,id
                FOR UPDATE SKIP LOCKED LIMIT 1
            ), targets AS (
                SELECT r.id FROM run r, first f WHERE r.id=f.id OR (
                   %s AND f.kind='market' AND r.kind=f.kind AND r.sku=f.sku
                   AND r.preview=f.preview AND r.prompt_version=f.prompt_version
                   AND r.prompt_override IS NOT DISTINCT FROM f.prompt_override AND r.state='queued' AND r.attempts=0 AND f.attempts=0
                ) FOR UPDATE OF r SKIP LOCKED
            )
            UPDATE run SET state='running',lease=gen_random_uuid(),attempts=attempts+1,
                deadline=now()+%s,started=clock_timestamp()
            WHERE id IN (SELECT id FROM targets) RETURNING *""",
            (combine, timedelta(seconds=pi.time_budget() + 240)),
        )


def claim():
    jobs = claim_batch(combine=False)
    return jobs[0] if jobs else None


def settings(conn, job):
    profile = one(conn, "SELECT * FROM agent_prompt WHERE kind=%s FOR SHARE", (job["kind"],))
    if not profile or profile["version"] != job["prompt_version"]:
        return None
    market = job["kind"] == "market"
    if market:
        row = one(conn, "SELECT * FROM market_rule WHERE region=%s FOR SHARE", (job["target"],))
        item = one(
            conn,
            "SELECT sku,name,series,specs FROM product WHERE sku=%s AND active FOR SHARE",
            (job["sku"],),
        )
        if not item:
            return None
    elif job["kind"] == "fx":
        if job["target"] != today().isoformat():
            return None
        row = one(conn, "SELECT * FROM fx_schedule WHERE id FOR UPDATE")
    else:
        row = one(conn, "SELECT * FROM news_source WHERE id=%s FOR SHARE", (job["target"],))
    if not row or (job["kind"] != "fx" and not row["enabled"]) or row["version"] != job["version"]:
        return None
    row["task_instruction"] = job["prompt_override"] or profile["instruction"]
    return (row, item if market else None)


def prepare(job):
    with db() as conn:
        spec = settings(conn, job)
        if not spec:
            return None
        rule, item = spec
        if item:
            identity = (job["sku"], job["target"], job["version"])
            prev = one(
                conn,
                """SELECT evidence->'quote'->>'url' AS url FROM observation
                WHERE sku=%s AND region=%s AND state='quoted' AND rule_version=%s
                ORDER BY id DESC LIMIT 1""",
                identity,
            )
            # Only URLs seen by Pi. Historical prices and page text are not evidence.
            prior = one(
                conn,
                """SELECT coalesce(result->'read_urls',result->'prior_attempt'->'read_urls') AS links
                FROM run WHERE kind='market' AND sku=%s AND target=%s AND version=%s
                AND state='failed' AND preview=%s AND prompt_version=%s
                AND prompt_override IS NOT DISTINCT FROM %s AND finished>now()-interval '7 days'
                ORDER BY finished DESC LIMIT 1""",
                (*identity, job["preview"], job["prompt_version"], job["prompt_override"]),
            )
            currencies = many(
                conn, "SELECT currency FROM cross_rate WHERE day=%s ORDER BY currency", (today(),)
            )
            context = {
                "product": item,
                "convertible_currencies": ["USD", "CNY", *(r["currency"] for r in currencies)],
                "region_id": rule["region"],
                "region": AREAS[rule["region"]],
                "instruction": rule["instruction"],
                "previous_url": prev and prev["url"],
                "previous_links": (job["result"].get("read_urls") or (prior and prior["links"]) or [])[
                    :16
                ],
                "retry_reason": job["result"].get("reason"),
            }
        elif job["kind"] == "fx":
            context = {"day": job["target"], "timezone": "Asia/Shanghai"}
        else:
            context = {
                **news_collection.window(conn, job, rule),
                "source": rule["name"],
                "kind": rule["kind"],
                "url": rule["url"],
                "instruction": rule["instruction"],
                "categories": many(
                    conn, "SELECT id,name,description FROM category WHERE enabled ORDER BY sort,seq"
                ),
                "themes": ["rack.webp", "inspection.webp", "warehouse.webp", "exhibit.webp"],
            }
        context["task_instruction"] = rule["task_instruction"]
    return rule, item, context


def investigate(job, context, rule):
    feed = {}
    kind = job["kind"]
    if kind == "news":
        return news_collection.investigate(job, context, rule)
    report, raw = research.research(SKILL[kind], context, feed)
    data = report.model_dump(mode="json")
    assets = []
    if kind == "fx" and report.status == "quoted":
        data.update(fx.convert(report.rates))
    return data, raw, assets, feed


def finish(job, prepared, result, started, assets=None, feed=None, failed=False):
    persisting = time.monotonic()
    with db() as conn:
        current = settings(conn, job)
        owned = one(
            conn,
            "SELECT * FROM run WHERE id=%s AND lease=%s AND state='running' FOR UPDATE",
            (job["id"], job["lease"]),
        )
        if not owned:
            return
        result["prompt_version"] = job["prompt_version"]
        state = "failed" if failed else "done"
        if not current or not prepared or current[1] != prepared[1]:
            state = "cancelled"
            result = {"reason": "configuration_changed"}
        elif (
            failed
            and result.get("batch_size", 0) > 1
            and job["attempts"] == 1
            and result["reason"]
            not in (
                "rate_limited",
                "search_rate_limited",
                "provider_error",
                "missing_model_configuration",
                "install_pi_runtime",
            )
        ):
            conn.execute(
                """UPDATE run SET state='queued',lease=NULL,deadline=NULL,result=%s WHERE id=%s""",
                (as_json(result), job["id"]),
            )
            return
        elif job["kind"] == "news":
            result["window"] = prepared[2]["window"]
            if failed:
                result["more"] = True
                result["unresolved"] = prepared[2]["unresolved"]
                result["continuation"] = prepared[2].get("continuation") or ""
            state = news_collection.finish(conn, job, result, assets, feed)
        elif not job["preview"]:
            if job["kind"] == "market":
                last = one(
                    conn,
                    """SELECT 1 FROM observation WHERE sku=%s AND region=%s AND collected_at>%s""",
                    (job["sku"], job["target"], job["started"]),
                )
                if not last:
                    fixing = adopted(conn, today())
                    result["fx_at_collection"] = fixing
                    currency = (result.get("quote") or {}).get("currency")
                    if currency and currency not in ("CNY", "USD"):
                        result["cross_at_collection"] = one(
                            conn,
                            "SELECT * FROM cross_rate WHERE day=%s AND currency=%s",
                            (fixing["day"], currency),
                        )
                    conn.execute(
                        """INSERT INTO observation(sku,region,rule_version,state,evidence,expires)
                    VALUES(%s,%s,%s,%s,%s,clock_timestamp()+%s)""",
                        (
                            job["sku"],
                            job["target"],
                            job["version"],
                            "failed" if failed else result["status"],
                            as_json(result),
                            timedelta(hours=current[0]["valid_hours"]),
                        ),
                    )
            elif job["kind"] == "fx":
                fx.save(conn, job, current[0], result)
        if job["result"].get("batch_size"):
            result["prior_attempt"] = job["result"]
        result.update(
            elapsed_ms=round((time.monotonic() - started) * 1000),
            persistence_ms=round((time.monotonic() - persisting) * 1000),
            queued_ms=round((job["started"] - job["created"]).total_seconds() * 1000),
        )
        conn.execute(
            """UPDATE run SET state=%s,result=%s,finished=clock_timestamp(),lease=NULL,
            deadline=NULL WHERE id=%s""",
            (state, as_json(result), job["id"]),
        )


def metrics(raw):
    return {
        "calls": raw.calls,
        "read_urls": list(raw.pages),
        "pi_elapsed_ms": raw.elapsed_ms,
        "startup_ms": raw.startup_ms,
        "model_wait_ms": raw.model_wait_ms,
        "search_ms": sum(
            c.get("duration_ms") or 0 for c in raw.calls if c["tool"] in ("web_search", "source_check")
        ),
        "fetch_ms": sum(c.get("duration_ms") or 0 for c in raw.calls if c["tool"] == "fetch_content"),
    }


def process_one(job):
    started = time.monotonic()
    prepared = prepare(job)
    if not prepared:
        finish(job, None, {}, started)
        return True
    rule, _, context = prepared
    try:
        result, raw, assets, feed = investigate(job, context, rule)
        result.update(**metrics(raw), skill=SKILL[job["kind"]])
        finish(job, prepared, result, started, assets, feed)
    except (
        pi.ResearchError,
        ArithmeticError,
        ValueError,
        KeyError,
        HTTPException,
        OSError,
        psycopg.Error,
        httpx.HTTPError,
    ) as exc:
        reason = str(exc) if isinstance(exc, pi.ResearchError) else type(exc).__name__
        logging.getLogger(__name__).warning("Job %s failed: %s", job["id"], reason)
        calls = getattr(exc, "trace", [])
        details = {
            "reason": reason,
            "calls": calls,
            "read_urls": list(
                dict.fromkeys(url for call in calls for url in call.get("read_urls", []))
            ),
        }
        finish(job, prepared, details, started, failed=True)
    return True


def once():
    job = claim()
    return bool(job and process_one(job))


def process_batch(jobs):
    if len(jobs) == 1:
        return process_one(jobs[0])
    started = time.monotonic()
    ready = []
    for job in jobs:
        plan = prepare(job)
        if plan:
            ready.append((job, plan))
        else:
            finish(job, None, {}, started)
    if not ready:
        return
    if len(ready) == 1:
        return process_one(ready[0][0])
    if any(plan[1] != ready[0][1][1] for _, plan in ready):
        for job, _ in ready:
            finish(job, None, {}, started)
        return
    try:
        results, raw = research.price_batch([plan[2] for _, plan in ready])
    except (pi.ResearchError, ValueError, OSError) as exc:
        failure = exc if isinstance(exc, pi.ResearchError) else pi.ResearchError(type(exc).__name__)
        results = {j["target"]: failure for j, _ in ready}
        raw = pi.Report({}, calls=failure.trace, elapsed_ms=round((time.monotonic() - started) * 1000))
        raw.pages = {url: "" for call in raw.calls for url in call.get("read_urls", [])}
    info = {**metrics(raw), "batch_size": len(ready), "skill": "gpu-reference-price"}
    for job, plan in ready:
        result = results[job["target"]]
        if isinstance(result, pi.ResearchError):
            finish(job, plan, {**info, "reason": str(result)}, started, failed=True)
        else:
            finish(job, plan, {**info, **result.model_dump(mode="json")}, started)


def tick():
    with db() as conn:
        for kind in ("fx", "market", "news"):
            schedule(conn, kind, due_only=True)
        ensure_market_rates(conn)


def ensure_market_rates(conn):
    """One shared FX lookup for a new collection, independent of the daily timer."""
    day = today()
    # An in-flight or finished FX lookup covers every market job already queued.
    # Don't spin when today's fixing has not been published. Manual rates win in fx.save.
    needed = one(
        conn,
        """SELECT 1 FROM run m
           WHERE m.kind='market' AND NOT m.preview AND m.state IN ('queued','running')
             AND (NOT EXISTS (SELECT 1 FROM fx WHERE day=%s)
                  OR NOT EXISTS (SELECT 1 FROM cross_rate WHERE day=%s AND origin='auto'))
             AND NOT EXISTS (
                 SELECT 1 FROM run f WHERE f.kind='fx' AND NOT f.preview AND f.target=%s
                     AND (f.state IN ('queued','running') OR f.finished >= m.created)
             ) LIMIT 1""",
        (day, day, day.isoformat()),
    )
    if needed:
        schedule(conn, "fx")


def serve(concurrency):
    if not 1 <= concurrency <= 8:
        raise ValueError("SUPPLY_WORKERS must be between 1 and 8")
    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        running = set()
        next_tick = 0
        while True:
            if time.monotonic() >= next_tick:
                tick()
                next_tick = time.monotonic() + 5
            while len(running) < concurrency:
                jobs = claim_batch()
                if not jobs:
                    break
                running.add(pool.submit(process_batch, jobs))
            if not running:
                time.sleep(1)
                continue
            finished, running = wait(running, timeout=1, return_when=FIRST_COMPLETED)
            for future in finished:
                if exc := future.exception():
                    logging.getLogger(__name__).error(
                        "Worker failed, lease will expire (%s)", type(exc).__name__
                    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--once", action="store_true", help="Process one queued job without scheduling")
    args = parser.parse_args()
    if args.once:
        once()
    else:
        serve(int(os.getenv("SUPPLY_WORKERS", "3")))
