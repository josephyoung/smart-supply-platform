"""Mechanical conversions and storage for rates selected by Pi."""

from datetime import datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal, localcontext
from zoneinfo import ZoneInfo

from app.storage.db import lock, many, one, today

BEIJING = ZoneInfo("Asia/Shanghai")


def at(day, clock):
    return datetime.combine(day, clock, BEIJING)


def adopted(conn, day):
    """An exact business-day read for writes, scheduling and history."""
    row = one(conn, "SELECT * FROM fx WHERE day=%s ORDER BY version DESC LIMIT 1", (day,))
    if not row:
        return {"day": day, "rate": None, "version": 0}
    return {**row, "rate": str(row["rate"])}


def effective(conn, day):
    """Serve the last known rate without creating an adoption for the requested day."""
    row = one(conn, "SELECT * FROM fx WHERE day<=%s ORDER BY day DESC,version DESC LIMIT 1", (day,))
    if not row:
        return {"day": day, "rate": None, "version": 0}
    if row["day"] < day:
        # The edit form must target today, where the first write still expects v0.
        row.update(
            source_day=row["source_day"] or row["day"],
            source_version=row["version"],
            day=day,
            version=0,
            carried_forward=True,
        )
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


def missing_currencies(conn, day):
    """Follow the displayed automatic price even if a newer lookup found no quote."""
    rows = many(
        conn,
        """
        WITH latest AS (
            SELECT DISTINCT ON (o.sku,o.region,o.state) o.sku,o.region,o.state,o.id,o.expires,
                   o.evidence->'quote'->>'currency' AS price_currency,
                   o.evidence->'sample'->>'currency' AS sample_currency
            FROM observation o JOIN market_rule r ON o.region=r.region
              AND o.rule_version BETWEEN r.price_version AND r.version AND NOT r.archived
            JOIN product p ON p.sku=o.sku AND p.active AND p.model_revision=o.model_revision
            LEFT JOIN manual_price m ON m.sku=o.sku AND m.region=o.region AND m.model_revision=o.model_revision
            WHERE r.enabled AND coalesce(m.mode,'auto')='auto' AND o.state <> 'failed'
              AND NOT coalesce(o.evidence->'review'->'pending' ? o.region, false)
            ORDER BY o.sku,o.region,o.state,o.id DESC
        ), needed AS (
            SELECT price_currency AS currency FROM latest WHERE state='quoted'
            UNION
            SELECT sample_currency FROM (
                SELECT DISTINCT ON (sku,region) sample_currency,expires
                FROM latest ORDER BY sku,region,id DESC
            ) samples WHERE expires>now()
        )
        SELECT currency FROM needed n CROSS JOIN fx_schedule s
        CROSS JOIN LATERAL (
            SELECT count(*) AS attempts, max(finished) AS last_finished,
                   bool_or(state IN ('queued','running')) AS active
            FROM run f WHERE kind='fx' AND NOT preview
              AND f.target=%s || '/' || n.currency AND state<>'cancelled'
        ) history
        WHERE n.currency NOT IN ('CNY','USD')
          AND NOT EXISTS(SELECT 1 FROM cross_rate x WHERE x.day=%s AND x.currency=n.currency)
          AND (history.attempts=0 OR (
              NOT history.active AND history.attempts<=s.max_retries
              AND history.last_finished<=now()-s.retry_minutes*interval '1 minute'
          ))
        ORDER BY currency
    """,
        (day.isoformat(), day),
    )
    return [row["currency"] for row in rows]


def supplemental_rate(rates, currency, usd_cny):
    """Convert a single published equation to USD per original unit."""
    with localcontext() as ctx:
        ctx.prec = 54
        (pair,) = [
            p for p in rates if {p["base"], p["quote"]} in ({currency, "USD"}, {currency, "CNY"})
        ]
        amount = Decimal(pair["value"]) / Decimal(pair.get("units", 1))
        if pair["base"] != currency:
            amount = 1 / amount
        if "CNY" in (pair["base"], pair["quote"]):
            amount /= Decimal(usd_cny)
        return amount


def daily_crosses(conn, day):
    """Select each currency as of day, retaining its date and original precision."""
    rows = many(
        conn,
        """SELECT DISTINCT ON (currency) * FROM cross_rate WHERE day<=%s
        ORDER BY currency,day DESC""",
        (day,),
    )
    ids = {r["run_id"] for r in rows if r["origin"] == "auto" and r["run_id"]}
    if ids:
        sources = many(
            conn,
            "SELECT id,result->'rates' AS rates,result->>'cross_currency' AS currency,"
            "result->>'adopted_rate' AS adopted_rate FROM run WHERE id=ANY(%s)",
            (list(ids),),
        )
        exact = {}
        for source in sources:
            if cur := source["currency"]:
                rate = supplemental_rate(source["rates"], cur, source["adopted_rate"])
                exact[source["id"]] = {cur: rate}
            elif source["rates"]:
                exact[source["id"]] = factors(source["rates"])[1]
        for row in rows:
            if row["origin"] == "auto":
                row["usd_per_unit"] = exact.get(row["run_id"], {}).get(
                    row["currency"], row["usd_per_unit"]
                )
    return {r["currency"]: r for r in rows}


def save(conn, job, rule, result):
    # Caller holds the schedule row lock. A preview never enters this function.
    day = today()
    if currency := job["target"].partition("/")[2]:
        result["cross_currency"] = currency
        if result.get("status") != "quoted":
            return
        lock(conn, "fx")
        current = adopted(conn, day)
        result["adopted_rate"] = current["rate"]
        value = supplemental_rate(result["rates"], currency, current["rate"])
        row = conn.execute(
            """INSERT INTO cross_rate(currency,day,usd_per_unit,source,origin,run_id)
            VALUES(%s,%s,%s,%s,'auto',%s) ON CONFLICT DO NOTHING RETURNING currency""",
            (currency, day, value, result["url"], job["id"]),
        ).fetchone()
        result["applied_crosses"] = [currency] if row else []
        return
    if result.get("status") != "quoted":
        if not job["fx_scheduled"] or not rule["enabled"]:
            return
        retry = datetime.now(BEIJING) + timedelta(minutes=rule["retry_minutes"])
        if rule["misses"] < rule["max_retries"] and retry.date() == day:
            conn.execute("UPDATE fx_schedule SET misses=misses+1,due=%s WHERE id", (retry,))
        else:
            # The timer already reserved the next business date on submission.
            conn.execute("UPDATE fx_schedule SET misses=0 WHERE id")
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
    # A successful manual recovery may settle a pending retry. A manual lookup
    # before the daily timer never moves that timer.
    conn.execute(
        """UPDATE fx_schedule SET last_day=%s,misses=0,
        due=CASE WHEN enabled AND (misses>0 OR due<=now()) THEN %s ELSE due END WHERE id""",
        (day, at(day + timedelta(days=1), rule["at_local"])),
    )
