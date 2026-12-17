from typing import Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import Field, HttpUrl

from app import contracts as res
from app.domain.prices import Region
from app.storage.db import DB, Form, Limit, Offset, Text, Version, check, get, key, lock, many, one

admin = APIRouter()


class Source(Form):
    name: Text
    kind: Literal["rss", "page", "search"]
    url: HttpUrl | None = None
    instruction: str = Field(max_length=3000, default="")
    interval_minutes: int = Field(default=120, ge=1, le=43200)
    enabled: bool = True


class EditSource(Form):
    expected_version: Version
    name: Text | None = None
    kind: Literal["rss", "page", "search"] | None = None
    url: HttpUrl | None = None
    instruction: str | None = None
    interval_minutes: int | None = None
    enabled: bool | None = None


class MarketRun(Form):
    sku: str | None = None
    region: Region | None = None
    preview: bool = False


class NewsRun(Form):
    source_id: str | None = None
    preview: bool = False


def save(conn, ident, body, create=False):
    if body.kind != "search" and (not body.url or body.url.scheme != "https"):
        raise HTTPException(422, "https_url_required")
    if body.kind == "search" and not body.instruction.strip():
        raise HTTPException(422, "search_instruction_required")
    values = {"id": ident, **body.model_dump(mode="json")}
    if create:
        return get(
            conn,
            """INSERT INTO news_source(id,name,kind,url,instruction,interval_minutes,enabled)
          VALUES(%(id)s,%(name)s,%(kind)s,%(url)s,%(instruction)s,%(interval_minutes)s,%(enabled)s) RETURNING *""",
            values,
        )
    return get(
        conn,
        """UPDATE news_source SET name=%(name)s,kind=%(kind)s,url=%(url)s,instruction=%(instruction)s,
        interval_minutes=%(interval_minutes)s,enabled=%(enabled)s,version=version+1,due=now() WHERE id=%(id)s RETURNING *""",
        values,
    )


@admin.get("/news-sources", response_model=res.Items[res.Source])
def sources(conn: DB):
    return {"items": many(conn, "SELECT * FROM news_source ORDER BY id")}


@admin.post("/news-sources", status_code=201, response_model=res.Source)
def create_source(body: Source, conn: DB):
    return save(conn, key(), body, True)


@admin.patch("/news-sources/{ident}", response_model=res.Source)
def update_source(ident: str, body: EditSource, conn: DB):
    old = get(conn, "SELECT * FROM news_source WHERE id=%s FOR UPDATE", (ident,))
    check(old, body.expected_version)
    values = {k: old[k] for k in Source.model_fields}
    values.update(body.model_dump(exclude_unset=True, exclude={"expected_version"}))
    return save(conn, ident, Source(**values))


@admin.delete("/news-sources/{ident}", response_model=res.Deleted)
def delete_source(ident: str, expected_version: Version, conn: DB):
    check(get(conn, "SELECT * FROM news_source WHERE id=%s FOR UPDATE", (ident,)), expected_version)
    conn.execute("DELETE FROM news_source WHERE id=%s", (ident,))
    return {"deleted": True}


def enqueue(conn, kind, target, version, sku=None, preview=False):
    args = (kind, target, version, sku, preview)
    row = one(
        conn,
        """INSERT INTO run(kind,target,version,sku,preview) VALUES (%s,%s,%s,%s,%s)
        ON CONFLICT DO NOTHING RETURNING id""",
        args,
    )
    if not row:
        row = get(
            conn,
            """SELECT id FROM run WHERE kind=%s AND target=%s AND version=%s
          AND sku IS NOT DISTINCT FROM %s AND preview=%s AND state IN ('queued','running')""",
            args,
        )
    return row["id"]


def schedule(conn, kind, target=None, sku=None, preview=False, due_only=False):
    lock(conn, "scheduler")
    if kind == "market":
        entries = many(
            conn,
            "SELECT *,region AS target FROM market_rule WHERE enabled AND instruction<>'' ORDER BY region FOR UPDATE",
        )
        products = many(conn, "SELECT sku FROM product WHERE active ORDER BY seq")
        names = [r["sku"] for r in products if sku is None or r["sku"] == sku]
        if sku and not names:
            raise HTTPException(404, "unknown_or_inactive_product")
    else:
        entries = many(
            conn, "SELECT *,id AS target FROM news_source WHERE enabled ORDER BY id FOR UPDATE"
        )
        names = [None]
    ids = []
    instant = get(conn, "SELECT now() AS instant")["instant"]
    for entry in entries:
        if target and entry["target"] != target or due_only and entry["due"] > instant:
            continue
        for name in names:
            ids.append(enqueue(conn, kind, entry["target"], entry["version"], name, preview))
        if due_only:
            table, primary = ("market_rule", "region") if kind == "market" else ("news_source", "id")
            conn.execute(
                f"UPDATE {table} SET due=now()+ interval '1 minute'*interval_minutes WHERE {primary}=%s",
                (entry["target"],),
            )
    if not ids and not due_only:
        raise HTTPException(409, "no_enabled_target_or_rule")
    return {"job_id": ids[0] if ids else None, "job_ids": ids}


@admin.post("/market-runs", status_code=202, response_model=res.Submitted)
def start_market(body: MarketRun, conn: DB):
    return schedule(conn, "market", body.region, body.sku, body.preview)


@admin.post("/news-runs", status_code=202, response_model=res.Submitted)
def start_news(body: NewsRun, conn: DB):
    return schedule(conn, "news", body.source_id, preview=body.preview)


@admin.get("/runs", response_model=res.Items[res.Run])
def runs(conn: DB, offset: Offset = 0, limit: Limit = 50):
    return {
        "items": many(
            conn, "SELECT * FROM run ORDER BY created DESC LIMIT %s OFFSET %s", (limit, offset)
        )
    }


@admin.get("/runs/{ident}", response_model=res.Run)
def status(ident: UUID, conn: DB):
    return get(conn, "SELECT * FROM run WHERE id=%s", (ident,))


@admin.post("/runs/{ident}/retry", status_code=202, response_model=res.Submitted)
def retry(ident: UUID, conn: DB):
    job = status(ident, conn)
    if job["state"] != "failed":
        raise HTTPException(409, "failed_run_required")
    return schedule(conn, job["kind"], job["target"], job["sku"], job["preview"])
