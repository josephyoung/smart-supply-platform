from datetime import UTC, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal, localcontext
from typing import Annotated

from fastapi import HTTPException
from pydantic import Field

from app.domain.fx import daily_crosses, effective
from app.storage.db import as_json, many, one, today

__all__ = ["Money", "Rate", "Region", "current_quotes", "money", "regions", "require_day"]

Region = Annotated[str, Field(min_length=1, pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]*$")]


def regions(conn):
    return many(conn, "SELECT * FROM market_rule WHERE NOT archived ORDER BY sort,region")


def publication_pending(evidence, region):
    return region in (evidence.get("review") or {}).get("pending", [])


Money = Annotated[Decimal, Field(ge=0, max_digits=18, decimal_places=2)]
Rate = Annotated[Decimal, Field(gt=0, max_digits=16, decimal_places=4)]


def money(value):
    if value is not None:
        with localcontext() as context:
            context.prec = 54
            return str(Decimal(value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def current_quotes(conn, skus, fx, admin=False):
    with localcontext() as context:
        context.prec = 54
        return _quotes(conn, skus, fx, admin)


def converted(value, currency, fx, cross):
    """Convert original units directly, rounding only the two display amounts."""
    rate = Decimal(fx["rate"]) if fx["rate"] else None
    usd = cny = cross_info = None
    if value is not None:
        value = Decimal(value)
        if currency == "CNY":
            cny = value
            if rate:
                usd = value / rate
        else:
            if currency == "USD":
                usd = value
            elif currency in cross:
                cross_info = cross[currency]
                usd = value * cross_info["usd_per_unit"]
            if rate and usd is not None:
                cny = usd * rate
    return {
        "reference_usd": money(usd),
        "reference_cny": money(cny),
        "original_amount": money(value),
        "original_currency": currency if value is not None else None,
        "cross_rate": cross_info,
        "conversion_status": "missing_cross_rate"
        if value is not None and usd is None and currency != "CNY"
        else "missing_fx"
        if value is not None and not rate
        else "ok"
        if value is not None
        else None,
    }


def converted_prices(value, maximum, currency, fx, cross):
    upper = converted(maximum, currency, fx, cross)
    return {
        **converted(value, currency, fx, cross),
        "original_amount_max": upper["original_amount"],
        "reference_usd_max": upper["reference_usd"],
        "reference_cny_max": upper["reference_cny"],
    }


def market_sample(sample, fx, cross):
    if not sample:
        return None
    return {
        **converted_prices(sample["amount"], sample.get("amount_max"), sample["currency"], fx, cross),
        "merchant": sample["merchant"],
        "source_url": sample["url"],
        "source_quoted_at": sample.get("source_quoted_at"),
        "basis": sample["basis"],
        "unit": sample["unit"],
    }


def _quotes(conn, skus, fx, admin):
    rules = regions(conn)
    manual = {
        (r["sku"], r["region"]): r
        for r in many(
            conn,
            "SELECT m.* FROM manual_price m JOIN product USING(sku,model_revision) WHERE sku=ANY(%s)",
            (skus,),
        )
    }
    # Read each outcome separately. A later failed lookup or an inquiry-only
    # listing describes the refresh, not the price or its original source.
    observations = {}
    rows = many(
        conn,
        """SELECT DISTINCT ON (o.sku,o.region,o.state) o.*
        FROM observation o JOIN market_rule r ON r.region=o.region
            AND o.rule_version BETWEEN r.price_version AND r.version AND NOT r.archived
        JOIN product p ON p.sku=o.sku AND p.model_revision=o.model_revision
        WHERE o.sku=ANY(%s) AND (state='failed' OR
            NOT coalesce(o.evidence->'review'->'pending' ? o.region, false))
        ORDER BY o.sku,o.region,o.state,o.id DESC""",
        (skus,),
    )
    for item in rows:
        observations.setdefault((item["sku"], item["region"]), {})[item["state"]] = item
    pending = {
        (r["sku"], r["target"]): r["state"]
        for r in many(
            conn,
            """SELECT j.sku,j.target,j.state FROM run j
      JOIN market_rule m ON m.region=j.target AND j.version=m.version
      JOIN product p ON p.sku=j.sku AND p.model_revision=j.model_revision
      WHERE kind='market' AND state IN ('queued','running') AND NOT preview AND j.sku=ANY(%s)""",
            (skus,),
        )
    }
    cross = daily_crosses(conn, fx["day"])
    now = datetime.now(UTC)
    result = {}
    for sku in skus:
        result[sku] = []
        for rule in rules:
            region = rule["region"]
            idx = (sku, region)
            override = manual.get(idx, {})
            mode = override.get("mode", "auto")
            outcomes = observations.get(idx, {})
            latest = max(outcomes.values(), key=lambda item: item["id"], default={})
            failure = latest if latest.get("state") == "failed" else None
            obs = outcomes.get("quoted") or outcomes.get("missing") or {}
            evidence = obs.get("evidence", {})
            quote = evidence.get("quote") or {}
            auto = mode == "auto" and "quoted" in outcomes
            refresh = pending.get(idx)
            if not refresh and (failure or (auto and latest["state"] == "missing")):
                refresh = latest["state"]
            value = None
            currency = "USD"
            if mode == "manual":
                value = override["amount"]
                status = "manual"
            elif mode == "clear":
                status = "cleared"
            elif auto:
                status = "expired" if obs["expires"] <= now else "fresh"
                value = quote["amount"]
                currency = quote["currency"]
            elif not rule["enabled"] or not rule["instruction"]:
                status = "unconfigured"
            else:
                status = refresh or ("missing" if obs else "awaiting_collection")
            needs_refresh = auto and (status == "expired" or latest["state"] != "quoted")
            listing = evidence.get("listing") if status == "missing" else None
            source = quote if auto else listing or {}
            ceiling = quote.get("amount_max") if auto else None
            displayed = {
                **converted_prices(value, ceiling, currency, fx, cross),
                "merchant": source.get("merchant"),
                "source_role": source.get("source_role"),
                "availability": quote.get("availability") if auto else None,
                "unit": quote.get("unit") if auto else None,
                "condition": quote.get("condition") if auto else None,
                "tax_shipping": quote.get("tax_shipping") if auto else None,
                "source_url": source.get("url"),
                "source_quoted_at": quote.get("source_quoted_at") if auto else None,
                "collected_at": obs.get("collected_at") if auto or status == "missing" else None,
                "expires_at": obs["expires"] if auto else None,
            }
            row = {
                "sku": sku,
                "region": region,
                "label": rule["label"],
                "mode": mode,
                "status": status,
                **displayed,
                "adopted_rate": fx["rate"],
                "fx_day": (fx.get("source_day") or fx["day"]) if fx["rate"] else None,
                "fx_version": fx.get("source_version") or fx["version"],
                "rule_version": rule["version"],
                "quote_rule_version": obs["rule_version"] if auto else None,
                "refresh_status": refresh,
                "needs_refresh": needs_refresh,
                "last_verified": displayed if needs_refresh else None,
            }
            if admin:
                sample = max(
                    (entry for state, entry in outcomes.items() if state != "failed"),
                    key=lambda item: item["id"],
                    default=None,
                )
                row.update(
                    market_sample=market_sample(sample["evidence"].get("sample"), fx, cross)
                    if mode == "auto" and rule["enabled"] and sample and sample["expires"] > now
                    else None,
                    version=override.get("version", 0),
                    evidence=evidence,
                    failure=failure["evidence"] if failure else None,
                )
            result[sku].append(row)
    return result


def require_day(day):
    if day != today():
        raise HTTPException(422, "expected_today_in_Asia_Shanghai")


def save(conn, job, rule, result, failed):
    """Persist only a current edition. Original receipts retain the rates at collection."""
    last = one(
        conn,
        """SELECT 1 FROM observation WHERE sku=%s AND region=%s
        AND model_revision=%s AND collected_at>%s""",
        (job["sku"], job["target"], job["model_revision"], job["started"]),
    )
    if last:
        return
    fixing = effective(conn, today())
    result["fx_at_collection"] = fixing
    currency = (result.get("quote") or {}).get("currency")
    if currency and currency not in ("CNY", "USD"):
        result["cross_at_collection"] = one(
            conn,
            "SELECT * FROM cross_rate WHERE day<=%s AND currency=%s ORDER BY day DESC LIMIT 1",
            (fixing["day"], currency),
        )
    conn.execute(
        """INSERT INTO observation(sku,region,rule_version,state,evidence,expires,model_revision)
    VALUES(%s,%s,%s,%s,%s,clock_timestamp()+%s,%s)""",
        (
            job["sku"],
            job["target"],
            job["version"],
            "failed" if failed or publication_pending(result, job["target"]) else result["status"],
            as_json(result),
            timedelta(hours=rule["valid_hours"]),
            job["model_revision"],
        ),
    )
