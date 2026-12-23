"""Lease tasks by SKU, committing each region independently. Never hold a database transaction while calling Pi."""

import argparse
import logging
import os
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from datetime import timedelta
from uuid import uuid4

import httpx
import psycopg
from fastapi import HTTPException

from app.agents import bulletin, market, pi, rates, usage
from app.domain import fx, prices
from app.jobs import news_collection
from app.jobs.context import prepare, settings
from app.jobs.scheduling import HEARTBEAT_SECONDS, can_continue, ensure_market_rates, heartbeat, tick
from app.storage.db import as_json, db, lock, many, one

SKILL = {"fx": rates.SKILL, "market": market.SKILL, "news": bulletin.SKILL}


def claim_batch(*, combine=True):
    # The optional independent review can use a second model budget.
    budget = pi.time_budget()
    with db() as conn:
        # Group only fresh jobs. Retries and expired leases run independently.
        lock(conn, "supply-claim")
        return many(
            conn,
            """WITH first AS (
                SELECT * FROM run WHERE kind IN ('market','news','fx') AND
                  (state='queued' OR (state='running' AND deadline<now()))
                ORDER BY (state='running') DESC,(kind='fx' AND NOT preview) DESC,
                    (news_backfill_days IS NOT NULL OR news_retry_of IS NOT NULL),created,id
                FOR UPDATE SKIP LOCKED LIMIT 1
            ), targets AS (
                SELECT r.id FROM run r, first f WHERE r.id=f.id OR (
                   %s AND f.kind='market' AND r.kind=f.kind AND r.sku=f.sku
                   AND r.model_revision=f.model_revision AND r.preview=f.preview AND r.prompt_version=f.prompt_version
                   AND r.prompt_override IS NOT DISTINCT FROM f.prompt_override AND r.state='queued' AND r.attempts=0 AND f.attempts=0
                ) FOR UPDATE OF r SKIP LOCKED
            )
            UPDATE run SET state='running',lease=gen_random_uuid(),attempts=attempts+1,
                deadline=now()+%s,started=clock_timestamp()
            WHERE id IN (SELECT id FROM targets) RETURNING *,
                (SELECT token_budget FROM collection_settings WHERE id) AS token_budget""",
            (combine, timedelta(seconds=max(budget + 240, 2 * budget + 60))),
        )


def claim():
    jobs = claim_batch(combine=False)
    return jobs[0] if jobs else None


def investigate(job, context, rule):
    feed = {}
    kind = job["kind"]
    if kind == "news":
        return news_collection.investigate(job, context, rule)
    report, raw = (market if kind == "market" else rates).collect(context)
    data = report.model_dump(mode="json")
    assets = []
    if kind == "fx" and report.status == "quoted":
        if not context.get("cross_currency"):
            data.update(fx.convert(report.rates))
        if report.omitted_rates:
            data["outcome"] = "partial"
    return data, raw, assets, feed


def needs_market_followup(job, result, failed):
    """Pi owns the research decision. Only interrupted batch transport is recovered separately."""
    if job["kind"] != "market" or not can_continue(job):
        return False
    # A completed delivery is terminal. Continuations belong to open tasks.
    if not failed and result.get("status") == "missing" and result.get("request_followup"):
        return True
    if result.get("batch_size", 0) < 2:
        return False
    if failed:
        return result.get("reason") not in {
            "rate_limited",
            "search_rate_limited",
            "provider_error",
            "missing_model_configuration",
            "install_pi_runtime",
            "skill_not_found",
            "invalid_search_configuration",
            "no_search_provider",
            "token_budget_exhausted",
        }
    # A submitted regional answer stands even if another region was interrupted.
    return False


def finish(job, prepared, result, started, assets=None, feed=None, failed=False):
    persisting = time.monotonic()
    with db() as conn:
        usage.persist(conn)
        current = settings(conn, job)
        owned = one(
            conn,
            "SELECT * FROM run WHERE id=%s AND lease=%s AND state='running' FOR UPDATE",
            (job["id"], job["lease"]),
        )
        if not owned:
            return
        result["prompt_version"] = job["prompt_version"]
        if prices.publication_pending(result, job["target"]):
            result.update(
                outcome="partial",
                status="review_pending",
                agent_reason=result.get("reason"),
                reason=result["review"].get("error", "review_incomplete"),
            )
            # A draft is available for diagnosis/retry, never as a live offer.
            result["draft"] = {k: result.pop(k) for k in ("quote", "sample") if k in result}
            result["request_followup"] = False
        state = "failed" if failed else "done"
        if not current or not prepared or current[1] != prepared.product:
            state = "cancelled"
            result = {"reason": "configuration_changed"}
        elif needs_market_followup(job, result, failed):
            state = "queued"
        elif job["kind"] == "news":
            result["window"] = prepared.context["window"]
            if failed:
                result["more"] = True
                result["unresolved"] = prepared.context["unresolved"]
                result["continuation"] = prepared.context.get("continuation") or ""
            state = news_collection.finish(conn, job, result, assets, feed)
            state = news_collection.continuation_state(job, result, state, prepared.context)
        elif not job["preview"]:
            if job["kind"] == "market":
                prices.save(conn, job, current[0], result, failed)
            elif job["kind"] == "fx":
                fx.save(conn, job, current[0], result)
        if meter := usage.current():
            result["usage"] = meter
        if result.get("request_followup") and state != "queued" and not can_continue(job):
            result["continuation_stopped"] = (
                "token_budget_exhausted" if usage.remaining() == 0 else "followup_budget_exhausted"
            )
        if job["result"]:
            result["prior_attempt"] = job["result"]
        result.update(
            elapsed_ms=round((time.monotonic() - started) * 1000),
            persistence_ms=round((time.monotonic() - persisting) * 1000),
            queued_ms=round((job["started"] - job["created"]).total_seconds() * 1000),
        )
        conn.execute(
            """UPDATE run SET state=%s,result=%s,finished=CASE WHEN %s THEN NULL ELSE clock_timestamp() END,lease=NULL,
            deadline=NULL WHERE id=%s""",
            (state, as_json(result), state == "queued", job["id"]),
        )


def metrics(raw):
    return {
        "skill_revision": raw.skill_revision,
        **({"review": raw.review} if raw.review else {}),
        "calls": raw.calls,
        "read_urls": list(raw.pages),
        "unread_urls": raw.unread_urls(),
        "interrupted": raw.interrupted,
        "pi_elapsed_ms": raw.elapsed_ms,
        "startup_ms": raw.startup_ms,
        "model_wait_ms": raw.model_wait_ms,
        "search_ms": sum(
            c.get("duration_ms") or 0 for c in raw.calls if c["tool"] in ("web_search", "source_check")
        ),
        "fetch_ms": sum(c.get("duration_ms") or 0 for c in raw.calls if c["tool"] == "fetch_content"),
    }


def failure_info(exc, raw=None):
    """Record technical diagnostics and the explanation supplied by Pi separately."""
    if raw is None:
        calls = getattr(exc, "trace", [])
        raw = pi.Report({}, calls=calls, skill_revision=getattr(exc, "skill_revision", "") or "")
        raw.pages = {url: "" for call in calls for url in call.get("read_urls", [])}
    details = metrics(raw)
    details["reason"] = str(exc) if isinstance(exc, pi.ResearchError) else type(exc).__name__
    if getattr(exc, "source", None):
        details["source_check"] = exc.source
    if getattr(exc, "detail", None):
        details["agent_reason"] = exc.detail
    return details


@usage.measure()
def process_one(job):
    started = time.monotonic()
    usage.inherit(job.get("result"), job.get("token_budget"))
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
        details = failure_info(exc)
        details["skill"] = SKILL[job["kind"]]
        logging.getLogger(__name__).warning("Job %s failed: %s", job["id"], details["reason"])
        finish(job, prepared, details, started, failed=True)
    return True


def once():
    job = claim()
    return bool(job and process_one(job))


@usage.measure()
def process_batch(jobs):
    if len(jobs) == 1:
        return process_one(jobs[0])
    usage.inherit(None, jobs[0].get("token_budget"))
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
    if any(plan.product != ready[0][1].product for _, plan in ready):
        for job, _ in ready:
            finish(job, None, {}, started)
        return
    try:
        results, raw = market.price_batch([plan.context for _, plan in ready])
    except (pi.ResearchError, ValueError, OSError) as exc:
        failure = exc if isinstance(exc, pi.ResearchError) else pi.ResearchError(type(exc).__name__)
        results = {j["target"]: failure for j, _ in ready}
        raw = pi.Report(
            {},
            calls=failure.trace,
            skill_revision=failure.skill_revision or "",
            elapsed_ms=round((time.monotonic() - started) * 1000),
        )
        raw.pages = {url: "" for call in raw.calls for url in call.get("read_urls", [])}
    info = {"batch_size": len(ready), "skill": market.SKILL}
    for job, plan in ready:
        result = results[job["target"]]
        failed = isinstance(result, pi.ResearchError)
        details = (
            failure_info(result, raw) if failed else {**metrics(raw), **result.model_dump(mode="json")}
        )
        try:
            finish(job, plan, {**info, **details}, started, failed=failed)
        except psycopg.Error as exc:
            # Each job owns its own transaction and lease. The database will
            # release a failed lease on expiry. Persist the remaining regions now.
            logging.getLogger(__name__).warning(
                "Region %s not committed (%s)", job["id"], type(exc).__name__
            )


def process_on_demand(jobs):
    """Consume submitted requests with their currency dependencies, without polling timers."""
    first = jobs[0]
    if first["preview"] or first["kind"] == "news":
        return process_batch(jobs)
    if first["kind"] == "market":
        with db() as conn:
            ensure_market_rates(conn)
    process_batch(jobs)
    # The original currency may only be known after the first quotation arrives.
    with db() as conn:
        ensure_market_rates(conn)


def serve(concurrency, *, queue_only=False):
    if concurrency < 1:
        raise ValueError("SUPPLY_WORKERS must be positive")
    process = process_on_demand
    worker_id = uuid4()
    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        running = set()
        next_tick = 0
        while True:
            if time.monotonic() >= next_tick:
                try:
                    manual = heartbeat(worker_id, queue_only)
                    process = process_on_demand if manual else process_batch
                    if not queue_only and not manual:
                        tick()
                except psycopg.Error as exc:
                    logging.getLogger(__name__).warning(
                        "Scheduler unavailable (%s)", type(exc).__name__
                    )
                next_tick = time.monotonic() + HEARTBEAT_SECONDS
            while len(running) < concurrency:
                try:
                    jobs = claim_batch()
                except psycopg.Error as exc:
                    logging.getLogger(__name__).warning("Queue unavailable (%s)", type(exc).__name__)
                    break
                if not jobs:
                    break
                running.add(pool.submit(process, jobs))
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
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--once", action="store_true", help="Process one queued job without scheduling")
    mode.add_argument(
        "--queue-only",
        action="store_true",
        help="Consume submitted jobs and required rates without running timers",
    )
    args = parser.parse_args()
    if args.once:
        once()
    else:
        serve(int(os.getenv("SUPPLY_WORKERS", "3")), queue_only=args.queue_only)
