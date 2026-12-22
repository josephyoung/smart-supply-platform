from datetime import date
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import Field

from app import contracts as res
from app.domain.prices import AREAS, Money, Rate, Region, adopted, current_quotes, require_day
from app.storage.db import DB, Form, Limit, Offset, Text, Version, check, get, lock, many, one, today

public = APIRouter()
admin = APIRouter()


class Exchange(Form):
    rate: Rate
    expected_version: Version


class Cross(Form):
    usd_per_unit: Decimal = Field(gt=0, max_digits=22, decimal_places=10)
    source: Text


class Manual(Form):
    expected_version: Version
    mode: Literal["manual", "clear", "auto"] = "manual"
    value: Money | None = None


class Changes(Form):
    changes: dict[Region, Manual] = Field(min_length=1)


class Rule(Form):
    expected_version: Version
    instruction: str | None = Field(None, max_length=4000)
    enabled: bool | None = None
    interval_minutes: int | None = Field(None, ge=1, le=43200)
    valid_hours: int | None = Field(None, ge=1, le=8760)


class Rules(Form):
    changes: dict[Region, Rule] = Field(min_length=1)


@admin.get("/fx/{day}", response_model=res.FX)
def fx(day: date, conn: DB):
    return adopted(conn, day)


@admin.put("/fx/{day}", response_model=res.FX)
def replace_fx(day: date, body: Exchange, conn: DB):
    require_day(day)
    lock(conn, "fx")
    check(adopted(conn, day), body.expected_version)
    conn.execute(
        "INSERT INTO fx(day,version,rate) VALUES(%s,%s,%s)", (day, body.expected_version + 1, body.rate)
    )
    return adopted(conn, day)


@admin.get("/fx/{day}/history", response_model=list[res.FX])
def history(day: date, conn: DB, period: Literal["day", "month", "year"] = "day"):
    if period != "day":
        # 月视图取每日末次记录，年视图取每月末次记录。
        start = day.replace(day=1, month=1 if period == "year" else day.month)
        return many(
            conn,
            """SELECT DISTINCT ON (bucket) day,rate::text,version,adopted,origin,source_url,
                      source_day,published_at,run_id
               FROM (SELECT *, date_trunc(%s, day::timestamp) AS bucket FROM fx
                     WHERE day >= %s AND day < %s + %s::interval) records
               ORDER BY bucket DESC, day DESC, version DESC""",
            ("month" if period == "year" else "day", start, start, "1 " + period),
        )

    return many(
        conn,
        """SELECT day,rate::text,version,adopted,origin,source_url,source_day,published_at,run_id
        FROM fx WHERE day=%s ORDER BY version DESC""",
        (day,),
    )


@admin.put("/fx/{day}/cross/{currency}", response_model=res.CrossRate)
def cross(day: date, currency: str, body: Cross, conn: DB):
    require_day(day)
    if (
        not currency.isascii()
        or not currency.isalpha()
        or not currency.isupper()
        or len(currency) != 3
        or currency in ("CNY", "USD")
    ):
        raise HTTPException(422, "expected_other_iso_currency")
    return get(
        conn,
        """INSERT INTO cross_rate(currency,day,usd_per_unit,source) VALUES(%s,%s,%s,%s) ON CONFLICT(currency,day)
        DO UPDATE SET usd_per_unit=excluded.usd_per_unit,source=excluded.source,origin='manual',run_id=NULL RETURNING *""",
        (currency, day, body.usd_per_unit, body.source),
    )


@admin.get("/market-rules", response_model=res.Items[res.Rule])
def rules(conn: DB):
    entries = {r["region"]: r for r in many(conn, "SELECT * FROM market_rule")}
    return {
        "items": [
            {**entries[k], "label": v, "configured": bool(entries[k]["instruction"])}
            for k, v in AREAS.items()
        ]
    }


@admin.patch("/market-rules", response_model=res.Items[res.Rule])
def edit_rules(body: Rules, conn: DB):
    for region, patch in sorted(body.changes.items()):
        old = get(conn, "SELECT * FROM market_rule WHERE region=%s FOR UPDATE", (region,))
        check(old, patch.expected_version)
        fields = patch.model_dump(exclude_none=True, exclude={"expected_version"})
        if "instruction" in fields:
            fields["instruction"] = fields["instruction"].strip()
        row = {**old, **fields}
        if row == old:
            continue
        conn.execute(
            """UPDATE market_rule SET instruction=%(instruction)s,enabled=%(enabled)s,
         interval_minutes=%(interval_minutes)s,valid_hours=%(valid_hours)s,version=version+1,due=now()
         WHERE region=%(region)s""",
            row,
        )
    return rules(conn)


@public.get("/v1/products/{sku}/references", response_model=list[res.Reference])
def references(sku: str, conn: DB, region: Region | None = None):
    get(conn, "SELECT 1 FROM product WHERE active AND sku=%s", (sku,))
    rows = current_quotes(conn, [sku], adopted(conn, today()))[sku]
    return [r for r in rows if region is None or r["region"] == region]


@admin.get("/products/{sku}/references", response_model=list[res.OwnerReference])
def managed(sku: str, conn: DB):
    get(conn, "SELECT 1 FROM product WHERE sku=%s", (sku,))
    return current_quotes(conn, [sku], adopted(conn, today()), True)[sku]


@admin.patch("/products/{sku}/references", response_model=list[res.OwnerReference])
def manual(sku: str, body: Changes, conn: DB):
    get(conn, "SELECT 1 FROM product WHERE sku=%s FOR UPDATE", (sku,))
    displayed = {row["region"]: row for row in managed(sku, conn)}
    for region, change in body.changes.items():
        old = one(conn, "SELECT * FROM manual_price WHERE sku=%s AND region=%s", (sku, region))
        check(old, change.expected_version)
        mode = change.mode
        # A four-row modal may send an unchanged automatic value back as plain USD.
        # Only an explicit mode change may pin that same price or an already blank row.
        if "mode" not in change.model_fields_set and "value" in change.model_fields_set:
            shown = displayed[region]["reference_usd"]
            if change.value == (Decimal(shown) if shown is not None else None):
                continue
        if mode == "manual" and change.value is None:
            if "value" not in change.model_fields_set:
                raise HTTPException(422, "missing_amount")
            mode = "clear"
        if mode != "manual" and change.value is not None:
            raise HTTPException(422, "unexpected_amount")
        if mode == displayed[region]["mode"] and (not old or old["amount"] == change.value):
            continue
        conn.execute(
            """INSERT INTO manual_price(sku,region,mode,amount) VALUES(%s,%s,%s,%s)
          ON CONFLICT(sku,region) DO UPDATE SET mode=excluded.mode, amount=excluded.amount,
          version=manual_price.version+1,updated=now()""",
            (sku, region, mode, change.value),
        )
    return managed(sku, conn)


@admin.get("/products/{sku}/references/{region}/history", response_model=list[res.Observation])
def observations(sku: str, region: Region, conn: DB, offset: Offset = 0, limit: Limit = 50):
    return many(
        conn,
        "SELECT * FROM observation WHERE sku=%s AND region=%s ORDER BY id DESC LIMIT %s OFFSET %s",
        (sku, region, limit, offset),
    )
