"""One metering scope per worker attempt, even when Pi covers multiple regions."""

import os
from collections import Counter
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import date, datetime
from math import ceil
from uuid import uuid4
from zoneinfo import ZoneInfo

from psycopg.types.json import Jsonb

_active = ContextVar("pi_usage", default=None)


@contextmanager
def measure():
    token = _active.set(
        {
            "id": uuid4().hex,
            "calls": 0,
            "reported_calls": 0,
            "by_skill": {},
            "day": datetime.now(ZoneInfo("Asia/Shanghai")).date().isoformat(),
            "budget": token_budget(),
        }
    )
    try:
        yield
    finally:
        _active.reset(token)


def token_budget(requested=None):
    """The deployment ceiling also applies to a budget set via the admin API."""
    ceiling = max(0, int(os.getenv("PI_TOKEN_BUDGET", "0"))) or None
    return min(requested, ceiling) if requested and ceiling else requested or ceiling


def time_budget():
    return max(1, int(os.getenv("PI_TIMEOUT", "180")))


def max_followups():
    return max(0, int(os.getenv("PI_MAX_FOLLOWUPS", "1")))


def refresh_lead():
    return max(0, int(os.getenv("SUPPLY_REFRESH_LEAD_MINUTES", str(ceil(time_budget() / 60)))))


def inherit(result, budget=None):
    """An automatic follow-up retains the model spend of its parent batch."""
    meter = _active.get()
    if meter is not None:
        meter["budget"] = token_budget(budget)
    if meter is not None and result:
        previous = result.get("usage") or {}
        meter["prior_tokens"] = previous.get("prior_tokens", 0) + previous.get("total", 0)


def remaining():
    meter = _active.get()
    if meter and meter.get("budget"):
        return max(0, meter["budget"] - meter.get("total", 0) - meter.get("prior_tokens", 0))
    return None


def record(skill, message):
    meter = _active.get()
    if meter is None:
        return
    group = meter["by_skill"].setdefault(skill, {"calls": 0, "reported_calls": 0})
    group["calls"] += 1
    meter["calls"] += 1
    data = message.get("usage")
    if not isinstance(data, dict):
        return

    def count(key):
        value = data.get(key)
        return value if type(value) is int and value > 0 else 0

    # Pi normalizes cache reads/writes separately. Reasoning is included in output.
    counts = {
        "input": count("input"),
        "output": count("output"),
        "cache_read": count("cacheRead"),
        "cache_write": count("cacheWrite"),
    }
    counts["total"] = count("totalTokens") or sum(counts.values())
    if not counts["total"]:
        return
    for target in (meter, group):
        target["reported_calls"] += 1
        for key, value in counts.items():
            target[key] = target.get(key, 0) + value
    if remaining() == 0:
        meter["budget_reached"] = True


def current():
    item = _active.get()
    if item and item["calls"]:
        return item


def persist(conn):
    if meter := current():
        conn.execute(
            """INSERT INTO pi_meter(meter_id,day,meter) VALUES (%s,%s,%s)
            ON CONFLICT DO NOTHING""",
            (meter["id"], meter["day"], Jsonb(meter)),
        )


def daily(conn, day: date):
    """Count shared model turns once. Prior attempts have their own usage IDs."""
    records = conn.execute(
        """WITH RECURSIVE attempts(body,started_day) AS (
             SELECT result,(started AT TIME ZONE 'Asia/Shanghai')::date FROM run
             WHERE started >= %s::date::timestamp AT TIME ZONE 'Asia/Shanghai'
               AND (started < (%s::date+1)::timestamp AT TIME ZONE 'Asia/Shanghai' OR result ? 'prior_attempt')
               AND result <> '{}'::jsonb
             UNION ALL
             SELECT body->'prior_attempt',started_day FROM attempts
             WHERE jsonb_typeof(body->'prior_attempt') = 'object'
           )
           SELECT body->'usage' AS meter FROM attempts
           WHERE coalesce((body->'usage'->>'day')::date,started_day)=%s
           UNION ALL SELECT meter FROM pi_meter WHERE day=%s""",
        (day, day, day, day),
    )
    totals, skills, seen = Counter(), {}, set()
    missing = reached = 0
    for row in records:
        item = row["meter"]
        if not item:
            missing += 1
            continue
        if item["id"] in seen:
            continue
        seen.add(item["id"])
        reached += int(bool(item.get("budget_reached")))
        for key, values in item["by_skill"].items():
            skills.setdefault(key, Counter()).update(values)
            totals.update(values)
    return {
        "day": day.isoformat(),
        "metered_groups": len(seen),
        "budget_reached_groups": reached,
        "unreported_calls": totals["calls"] - totals["reported_calls"],
        "task_records_without_meter": missing,
        "usage": dict(totals) or None,
        "by_skill": skills,
    }


if __name__ == "__main__":
    import argparse
    import json

    from app.storage.db import db, today

    parser = argparse.ArgumentParser(description="Pi usage by job start day in Asia/Shanghai")
    parser.add_argument("day", nargs="?", type=date.fromisoformat, default=today())
    args = parser.parse_args()
    with db() as conn:
        conn.execute("SET TRANSACTION READ ONLY")
        print(json.dumps(daily(conn, args.day), indent=2))
