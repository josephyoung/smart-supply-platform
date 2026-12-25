import csv
import io
import re
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, UploadFile
from pydantic import Field, ValidationError, field_validator

from app import contracts as res
from app.auth.dependencies import Current, admin_router
from app.domain import media
from app.domain.fx import effective
from app.domain.prices import Money, current_quotes, money
from app.storage.db import (
    DB,
    Form,
    Limit,
    Offset,
    Text,
    Version,
    as_json,
    check,
    get,
    key,
    many,
    paginate,
    today,
)

public = APIRouter()
admin = admin_router()
Count = Annotated[int, Field(ge=0, le=2147483647)]
HEADER = ["型号", "今日底价", "国内仓库存", "海外仓库存"]


class Quote(Form):
    expected_version: Version
    owner_floor_cny: Money | None = None
    domestic: Count | None = None
    overseas: Count | None = None
    domestic_location: Text | None = None
    overseas_location: Text | None = None


class Product(Form):
    sku: str = Field(default_factory=key, pattern=r"^[A-Za-z0-9_-]{1,80}$")
    name: Text
    brand: str = Field(default="", max_length=300)
    series: Text
    intro: str = ""
    unit: Text = "台"
    specs: dict[str, str] = Field(default_factory=dict)
    image: str | None = None
    active: bool = True
    owner_floor_cny: Money | None = None
    platform_price_cny: Money | None = None
    domestic: Count | None = None
    overseas: Count | None = None
    domestic_location: Text | None = None
    overseas_location: Text | None = None

    @field_validator("name")
    @classmethod
    def validate_name(cls, value):
        if "," in value:
            raise ValueError("model_contains_comma")
        return value


class Edit(Quote):
    name: Text | None = None
    brand: str | None = Field(default=None, max_length=300)
    series: Text | None = None
    intro: str | None = None
    unit: Text | None = None
    specs: dict[str, str] | None = None
    image: str | None = None
    active: bool | None = None


class Retail(Form):
    expected_version: Version
    platform_price_cny: Money | None


class Import(Form):
    content: str = Field(max_length=2_000_000)


# The two prices change independently. A withdrawal is a dated decision, so it
# must win over all earlier retail values, including after a floor-only import.
SELECT = """SELECT p.*, f.floor AS owner_floor_cny, f.day AS owner_floor_day,
                   r.retail AS platform_price_cny,
                   CASE WHEN r.retail IS NOT NULL THEN r.day END AS platform_price_day
    FROM product p CROSS JOIN (SELECT %s::date AS day) cutoff
    LEFT JOIN LATERAL (
        SELECT floor,day FROM daily WHERE sku=p.sku AND day<=cutoff.day AND floor IS NOT NULL
        ORDER BY day DESC LIMIT 1
    ) f ON true
    LEFT JOIN LATERAL (
        SELECT retail,day FROM daily WHERE sku=p.sku AND day<=cutoff.day
          AND (retail IS NOT NULL OR retail_withdrawn)
        ORDER BY day DESC LIMIT 1
    ) r ON true"""


def product(conn, sku, editing=False):
    return get(
        conn, SELECT + " WHERE p.sku=%s" + (" FOR UPDATE OF p" if editing else ""), (today(), sku)
    )


def search_terms(row):
    return " ".join(
        (row["brand"], row["name"], row["series"], row["sku"], *row["specs"].values())
    ).casefold()


def show(row, admin=False):
    item = {**row, "platform_price_cny": money(row["platform_price_cny"])}
    item.pop("seq")
    if admin:
        item["owner_floor_cny"] = money(row["owner_floor_cny"])
    else:
        item.pop("owner_floor_cny")
        item.pop("owner_floor_day")
    return item


def persist(conn, item, creating):
    image = media.resolve(conn, item.image)
    if item.image and not image:
        raise HTTPException(422, "invalid_product_image")
    values = (
        item.name,
        item.brand.strip(),
        item.series,
        item.unit,
        item.intro,
        as_json(item.specs),
        image,
        item.active,
        item.domestic,
        item.overseas,
        item.domestic_location,
        item.overseas_location,
        item.sku,
    )
    if creating:
        conn.execute(
            """INSERT INTO product(name,brand,series,unit,intro,specs,image,active,domestic,overseas,
        domestic_location,overseas_location,sku) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            values,
        )
    else:
        conn.execute(
            """UPDATE product SET name=%s,brand=%s,series=%s,unit=%s,intro=%s,specs=%s,image=%s,active=%s,
            domestic=%s,overseas=%s,domestic_location=%s,overseas_location=%s,version=version+1,
            updated=now() WHERE sku=%s""",
            values,
        )
    # 仅新建时一并写入对客价。之后改资料、底价或导入库存都不能覆盖它。
    initial_price = item.platform_price_cny if creating else None
    if item.owner_floor_cny is not None or initial_price is not None:
        conn.execute(
            """INSERT INTO daily(sku,day,floor,retail) VALUES(%s,%s,%s,%s)
            ON CONFLICT(sku,day) DO UPDATE SET floor=excluded.floor""",
            (item.sku, today(), item.owner_floor_cny, initial_price),
        )
    media.record_links(conn, "product", item.sku, item.name, [image])
    return show(product(conn, item.sku), True)


@admin.post("/products", status_code=201, response_model=res.OwnerProduct)
def create(body: Product, conn: DB, actor: Current):
    if body.owner_floor_cny is not None or body.platform_price_cny is not None:
        actor.require("products.price")
    return persist(conn, body, True)


@admin.get("/products", response_model=res.Inventory)
def products(conn: DB, q: str = "", offset: Offset = 0, limit: Limit = 100):
    day = today()
    rows = many(conn, SELECT + " ORDER BY p.seq", (day,))
    return {
        "day": day,
        **paginate(
            [show(r, True) for r in rows if q.strip().casefold() in search_terms(r)],
            offset,
            limit,
        ),
    }


@admin.get("/products/{sku}", response_model=res.OwnerProduct)
def single(sku: str, conn: DB):
    return show(product(conn, sku), True)


@admin.patch("/products/{sku}", response_model=res.OwnerProduct)
def update(sku: str, body: Edit, conn: DB, actor: Current):
    if "owner_floor_cny" in body.model_fields_set:
        actor.require("products.price")
    row = product(conn, sku, True)
    check(row, body.expected_version)
    data = {k: row[k] for k in Product.model_fields}
    data.update(body.model_dump(exclude_unset=True, exclude={"expected_version"}))
    if row["owner_floor_cny"] is not None and data["owner_floor_cny"] is None:
        raise HTTPException(422, "floor_cannot_be_cleared")
    # Stock and catalogue edits must not republish yesterday's floor as today's.
    if "owner_floor_cny" not in body.model_fields_set:
        data["owner_floor_cny"] = None
    saved = persist(conn, Product(**data), False)
    if saved["model_revision"] != row["model_revision"] and all(
        saved[k] == row[k] for k in ("unit", "brand", "specs")
    ):
        # A catalogue rename preserves the owner's explicit pricing for the same
        # SKU. Changed hardware or sales units require a new manual entry.
        conn.execute(
            """INSERT INTO manual_price(sku,region,mode,amount,version,updated,model_revision)
            SELECT sku,region,mode,amount,version,updated,%s FROM manual_price
            WHERE sku=%s AND model_revision=%s""",
            (saved["model_revision"], sku, row["model_revision"]),
        )
    return saved


@admin.put("/products/{sku}/daily-quote", response_model=res.OwnerProduct)
def quote(sku: str, body: Quote, conn: DB, actor: Current):
    return update(sku, Edit(**body.model_dump(exclude_unset=True)), conn, actor)


@admin.put("/products/{sku}/platform-price", response_model=res.OwnerProduct)
def platform_price(sku: str, body: Retail, conn: DB):
    check(product(conn, sku, True), body.expected_version)
    conn.execute(
        """INSERT INTO daily(sku,day,retail,retail_withdrawn) VALUES(%s,%s,%s,%s)
        ON CONFLICT(sku,day) DO UPDATE SET retail=excluded.retail,
            retail_withdrawn=excluded.retail_withdrawn""",
        (sku, today(), body.platform_price_cny, body.platform_price_cny is None),
    )
    conn.execute("UPDATE product SET updated=now(),version=version+1 WHERE sku=%s", (sku,))
    return single(sku, conn)


@public.get("/v1/series", response_model=res.Items[res.Series])
def series(conn: DB):
    return {
        "items": many(
            conn,
            "SELECT series,count(*) AS count FROM product WHERE active GROUP BY series ORDER BY min(seq)",
        )
    }


def card(row, refs):
    priced = [r for r in refs if r["reference_usd"] is not None]
    lowest = min(
        priced,
        key=lambda r: (Decimal(r["reference_usd"]), r["needs_refresh"]),
        default=None,
    )
    return {
        **show(row),
        "global_reference_min_usd": lowest["reference_usd"] if lowest else None,
        "global_reference_min_needs_refresh": lowest["needs_refresh"] if lowest else False,
        "global_reference_min_collected_at": lowest["collected_at"] if lowest else None,
        "reference_count": len(priced),
        "starting_at": len(priced) > 1 or any(r.get("reference_usd_max") for r in priced),
    }


@public.get("/v1/products", response_model=res.Catalog)
def catalogue(
    conn: DB,
    q: str = "",
    series: str | None = None,
    stock: Literal["all", "any", "domestic", "overseas"] = "all",
    order: Literal["default", "asc", "desc"] = "default",
    offset: Offset = 0,
    limit: Limit = 100,
):
    day = today()
    rows = many(conn, SELECT + " WHERE p.active ORDER BY p.seq", (day,))
    matches = []
    for row in rows:
        keyword = search_terms(row)
        if series and row["series"] != series or not all(t in keyword for t in q.casefold().split()):
            continue
        if stock == "any" and not (row["domestic"] or row["overseas"]):
            continue
        if stock in ("domestic", "overseas") and not row[stock]:
            continue
        matches.append(row)
    if order != "default":
        factor = 1 if order == "asc" else -1
        matches.sort(
            key=lambda p: (p["platform_price_cny"] is None, (p["platform_price_cny"] or 0) * factor)
        )
    fx = effective(conn, day)
    selected = matches[offset : offset + limit]
    quotes = current_quotes(conn, [p["sku"] for p in selected], fx)
    latest = get(
        conn,
        """SELECT greatest(
      (SELECT max(updated) FROM product WHERE active),
      (SELECT max(manual_price.updated) FROM manual_price JOIN product USING(sku,model_revision) WHERE active),
      (SELECT max(collected_at) FROM observation JOIN product USING(sku,model_revision) WHERE active),
      (SELECT max(adopted) FROM fx WHERE day<=%s)
    ) AS changed""",
        (day,),
    )
    return {
        "day": day,
        "updated_at": latest["changed"],
        "fx": fx,
        "total": len(matches),
        "items": [card(p, quotes[p["sku"]]) for p in selected],
    }


@public.get("/v1/products/{sku}", response_model=res.Detail)
def details(sku: str, conn: DB):
    row = get(conn, SELECT + " WHERE p.sku=%s AND active", (today(), sku))
    fx = effective(conn, today())
    refs = current_quotes(conn, [sku], fx)[sku]
    return {**card(row, refs), "references": refs, "fx": fx}


@admin.get("/quote-imports/sample", response_model=dict[str, str])
def sample(conn: DB):
    lines = [",".join(HEADER)]
    for row in many(conn, "SELECT name FROM product ORDER BY seq LIMIT 2"):
        lines.append(f"{row['name']},100.00,1,0")
    return {"content": "\n".join(lines)}


@admin.post("/quote-imports/preview", response_model=res.Preview)
def preview(body: Import, conn: DB):
    errors = []
    changes = []
    rows = csv.reader(io.StringIO(body.content.lstrip("\ufeff").strip()), strict=True)
    inventory = {p["name"]: p for p in many(conn, SELECT, (today(),))}
    seen = set()
    try:
        if [c.strip() for c in next(rows, [])] != HEADER:
            raise HTTPException(422, {"line": 1, "expected": HEADER})
        for line in rows:
            if not line or len(line) == 1 and not line[0].strip():
                continue
            try:
                name, price, cn, abroad = (c.strip() for c in line)
                if name not in inventory or name in seen or not re.fullmatch(r"\d+(\.\d{1,2})?", price):
                    raise ValueError()
                if any(v and not v.isascii() or v and not v.isdigit() for v in (cn, abroad)):
                    raise ValueError()
                row = inventory[name]
                new = Quote(
                    expected_version=row["version"],
                    owner_floor_cny=price,
                    domestic=cn or None,
                    overseas=abroad or None,
                )
                seen.add(name)
                changes.append(
                    {
                        "line": rows.line_num,
                        "sku": row["sku"],
                        "name": name,
                        "before": {
                            k: show(row, True)[k] for k in ("domestic", "overseas", "owner_floor_cny")
                        },
                        "after": new.model_dump(mode="json", exclude_unset=True),
                    }
                )
            except (ValueError, ValidationError):
                errors.append({"line": rows.line_num, "error": "请核对型号、重复行、列数和数值"})
    except csv.Error:
        errors.append({"line": rows.line_num, "error": "CSV 格式错误"})
    batch = None
    if changes and not errors:
        batch = get(
            conn,
            "INSERT INTO import_batch(day,changes) VALUES(%s,%s) RETURNING id",
            (today(), as_json(changes)),
        )["id"]
    return {"id": batch, "changes": changes, "errors": errors, "can_apply": bool(batch)}


@admin.post("/quote-imports/file", response_model=res.Preview)
def preview_file(file: UploadFile, conn: DB):
    try:
        return preview(Import(content=file.file.read(8_000_001).decode("utf-8-sig")), conn)
    except UnicodeError as exc:
        raise HTTPException(422, "expected_utf8") from exc


@admin.post("/quote-imports/{ident}/apply", response_model=res.Applied)
def apply(ident: UUID, conn: DB, actor: Current):
    batch = get(conn, "SELECT * FROM import_batch WHERE id=%s FOR UPDATE", (ident,))
    if not batch["applied"]:
        if batch["day"] != today():
            raise HTTPException(409, "preview_expired")
        for change in sorted(batch["changes"], key=lambda c: c["sku"]):
            quote(change["sku"], Quote(**change["after"]), conn, actor)
        conn.execute("UPDATE import_batch SET applied=true WHERE id=%s", (ident,))
    return {"id": ident, "count": len(batch["changes"]), "applied": True}
