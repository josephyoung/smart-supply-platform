from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal, localcontext
from typing import Annotated, Literal

from fastapi import HTTPException
from pydantic import Field

from app.storage.db import many, one, today

Region = Literal["CN_MAINLAND", "NORTH_AMERICA", "EUROPE", "APAC_EX_CN"]
AREAS = {
    "CN_MAINLAND": "中国大陆",
    "NORTH_AMERICA": "北美",
    "EUROPE": "欧洲",
    "APAC_EX_CN": "亚太（不含中国大陆）",
}
Money = Annotated[Decimal, Field(ge=0, max_digits=18, decimal_places=2)]
Rate = Annotated[Decimal, Field(gt=0, max_digits=16, decimal_places=4)]


def money(value):
    if value is not None:
        with localcontext() as context:
            context.prec = 54
            return str(Decimal(value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def adopted(conn, day):
    row = one(conn, "SELECT * FROM fx WHERE day=%s ORDER BY version DESC LIMIT 1", (day,))
    if not row:
        return {"day": day, "rate": None, "version": 0}
    return {**row, "rate": str(row["rate"])}


def current_quotes(conn, skus, fx, admin=False):
    with localcontext() as context:
        context.prec = 54
        return _quotes(conn, skus, fx, admin)


def _quotes(conn, skus, fx, admin):
    rules = {r["region"]: r for r in many(conn, "SELECT * FROM market_rule")}
    manual = {
        (r["sku"], r["region"]): r
        for r in many(conn, "SELECT * FROM manual_price WHERE sku=ANY(%s)", (skus,))
    }
    latest = {}
    failures = {}
    rows = many(
        conn,
        """SELECT DISTINCT ON (o.sku,o.region,(state='failed')) o.*
        FROM observation o JOIN market_rule r ON r.region=o.region AND r.version=o.rule_version
        WHERE o.sku=ANY(%s) ORDER BY o.sku,o.region,(state='failed'),o.id DESC""",
        (skus,),
    )
    for item in rows:
        target = failures if item["state"] == "failed" else latest
        target[item["sku"], item["region"]] = item
    pending = {
        (r["sku"], r["target"]): r["state"]
        for r in many(
            conn,
            """SELECT j.* FROM run j
      JOIN market_rule m ON m.region=j.target AND j.version=m.version
      WHERE kind='market' AND state IN ('queued','running') AND NOT preview AND sku=ANY(%s)""",
            (skus,),
        )
    }
    cross = {
        r["currency"]: r for r in many(conn, "SELECT * FROM cross_rate WHERE day=%s", (fx["day"],))
    }
    result = {}
    for sku in skus:
        result[sku] = []
        for region, label in AREAS.items():
            idx = (sku, region)
            override = manual.get(idx, {})
            mode = override.get("mode", "auto")
            rule = rules[region]
            obs = latest.get(idx, {})
            failure = failures.get(idx)
            if failure and obs and failure["id"] < obs["id"]:
                failure = None
            evidence = obs.get("evidence", {})
            quote = evidence.get("quote") or {}
            status = "missing" if obs else "awaiting_collection"
            value = None
            currency = "USD"
            if mode == "manual":
                value = override["amount"]
                status = "manual"
            elif mode == "clear":
                status = "cleared"
            elif not rule["enabled"] or not rule["instruction"]:
                status = "unconfigured"
            elif obs and obs["expires"] <= datetime.now(UTC):
                status = "expired"
            elif obs and obs["state"] == "quoted":
                status = "fresh"
                value = Decimal(quote["amount"])
                currency = quote["currency"]
            elif failure:
                status = "failed"
            elif idx in pending:
                status = pending[idx]
            usd = cny = None
            cross_info = None
            if value is not None:
                rate = Decimal(fx["rate"]) if fx["rate"] else None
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
            auto = status == "fresh"
            row = {
                "sku": sku,
                "region": region,
                "label": label,
                "mode": mode,
                "status": status,
                "reference_usd": money(usd),
                "reference_cny": money(cny),
                "original_amount": money(value),
                "original_currency": currency if value is not None else None,
                "cross_rate": cross_info,
                "conversion_status": "missing_cross_rate"
                if value is not None and usd is None and currency != "CNY"
                else "missing_fx"
                if value is not None and not fx["rate"]
                else "ok"
                if value is not None
                else None,
                "adopted_rate": fx["rate"],
                "fx_version": fx["version"],
                "rule_version": rule["version"],
                "merchant": quote.get("merchant") if auto else None,
                "source_url": quote.get("url") if auto else None,
                "source_quoted_at": quote.get("source_quoted_at") if auto else None,
                "collected_at": obs.get("collected_at") if auto else None,
                "refresh_status": pending.get(idx) or ("failed" if failure else None),
            }
            if admin:
                row.update(
                    version=override.get("version", 0),
                    evidence=evidence,
                    failure=failure["evidence"] if failure else None,
                )
            result[sku].append(row)
    return result


def require_day(day):
    if day != today():
        raise HTTPException(422, "expected_today_in_Asia_Shanghai")
