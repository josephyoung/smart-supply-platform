"""Mechanical conversions and storage for rates selected by Pi."""

from datetime import datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal, localcontext
from zoneinfo import ZoneInfo

from app.storage.db import lock, many, one, today

BEIJING = ZoneInfo("Asia/Shanghai")


def at(day, clock):
    return datetime.combine(day, clock, BEIJING)


def adopted(conn, day):
    row = one(conn, "SELECT * FROM fx WHERE day=%s ORDER BY version DESC LIMIT 1", (day,))
    if not row:
        return {"day": day, "rate": None, "version": 0}
    return {**row, "rate": str(row["rate"])}


def factors(pairs):
    """Each equation is units * base = value * quote. Never infer the currency from a symbol."""
    with localcontext() as ctx:
        ctx.prec = 54
        ctx.rounding = ROUND_HALF_UP
        values = {}
        for pair in pairs:
            a, b = pair["base"], pair["quote"]
            value, units = Decimal(pair["value"]), Decimal(pair.get("units", 1))
            if a == b or (a, b) in values:
                raise ValueError("ambiguous_pair")
            values[a, b] = value / units
            values[b, a] = units / value
        usd_cny = values["USD", "CNY"]
        crosses = {}
        for pair in pairs:
            a, b = pair["base"], pair["quote"]
            cur = b if a in ("USD", "CNY") else a
            if cur in ("USD", "CNY"):
                continue
            if cur in crosses:
                raise ValueError("ambiguous_pair")
            rate = values.get((cur, "USD"))
            if rate is None:
                rate = values[cur, "CNY"] / usd_cny
            crosses[cur] = rate
        return usd_cny, crosses


def convert(pairs):
    usd_cny, crosses = factors([p.model_dump() for p in pairs])
    return {
        "rate": str(usd_cny.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)),
        "cross_rates": {
            cur: str(rate.quantize(Decimal("0.0000000001"), rounding=ROUND_HALF_UP))
            for cur, rate in crosses.items()
        },
    }


def daily_crosses(conn, day):
    """Recover original precision for large JPY/KRW amounts from the same FX run."""
    rows = many(conn, "SELECT * FROM cross_rate WHERE day=%s", (day,))
    ids = {r["run_id"] for r in rows if r["origin"] == "auto" and r["run_id"]}
    if ids:
        sources = many(
            conn, "SELECT id,result->'rates' AS rates FROM run WHERE id=ANY(%s)", (list(ids),)
        )
        exact = {s["id"]: factors(s["rates"])[1] for s in sources if s["rates"]}
        for row in rows:
            if row["origin"] == "auto":
                row["usd_per_unit"] = exact.get(row["run_id"], {}).get(
                    row["currency"], row["usd_per_unit"]
                )
    return {r["currency"]: r for r in rows}


def save(conn, job, rule, result):
    # Caller holds the schedule row lock. A preview never enters this function.
    day = today()
    if result.get("status") != "quoted":
        if rule["enabled"] and rule["misses"] < rule["max_retries"]:
            conn.execute("""UPDATE fx_schedule SET misses=misses+1,
                due=least(due,now()+retry_minutes*interval '1 minute') WHERE id""")
        elif rule["enabled"]:
            conn.execute(
                "UPDATE fx_schedule SET misses=0,due=%s WHERE id",
                (at(day + timedelta(days=1), rule["at_local"]),),
            )
        return
    lock(conn, "fx")
    current = adopted(conn, day)
    if current.get("origin") == "manual":
        result["applied"] = "manual_preserved"
    elif current["rate"] != result["rate"]:
        conn.execute(
            """INSERT INTO fx(day,version,rate,origin,source_url,source_day,published_at,run_id)
            VALUES(%s,%s,%s,'auto',%s,%s,%s,%s)""",
            (
                day,
                current["version"] + 1,
                result["rate"],
                result["url"],
                result["source_day"],
                result["published_at"],
                job["id"],
            ),
        )
        result["applied"] = "updated"
    else:
        result["applied"] = "unchanged"
    updated = []
    for currency, rate in result["cross_rates"].items():
        row = conn.execute(
            """INSERT INTO cross_rate(currency,day,usd_per_unit,source,origin,run_id)
            VALUES(%s,%s,%s,%s,'auto',%s)
            ON CONFLICT(currency,day) DO UPDATE SET usd_per_unit=excluded.usd_per_unit,
              source=excluded.source,run_id=excluded.run_id
            WHERE cross_rate.origin='auto' RETURNING currency""",
            (currency, day, rate, result["url"], job["id"]),
        ).fetchone()
        if row:
            updated.append(currency)
    result["applied_crosses"] = updated
    result["adopted"] = adopted(conn, day)
    conn.execute(
        """UPDATE fx_schedule SET last_day=%s,misses=0,
        due=CASE WHEN enabled THEN %s END WHERE id""",
        (day, at(day + timedelta(days=1), rule["at_local"])),
    )
