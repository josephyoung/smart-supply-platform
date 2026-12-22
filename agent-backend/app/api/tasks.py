from datetime import time, timedelta
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import Field, HttpUrl, model_validator

from app import contracts as res
from app.domain import fx
from app.domain.prices import Region
from app.storage.db import (
    DB,
    Form,
    Limit,
    Offset,
    Text,
    Version,
    check,
    get,
    key,
    lock,
    many,
    one,
    today,
)

admin = APIRouter()


class Source(Form):
    name: Text
    kind: Literal["rss", "page", "search"]
    url: HttpUrl | None = None
    instruction: str = Field(max_length=3000, default="")
    interval_minutes: int = Field(default=120, ge=1, le=43200)
    enabled: bool = True
    backfill_days: int = Field(default=30, ge=1, le=3650, description="首次采集或变更配置后的回溯天数")


class EditSource(Form):
    expected_version: Version
    name: Text | None = None
    kind: Literal["rss", "page", "search"] | None = None
    url: HttpUrl | None = None
    instruction: str | None = None
    interval_minutes: int | None = None
    backfill_days: int | None = Field(None, ge=1, le=3650)
    enabled: bool | None = None


Kind = Literal["fx", "market", "news"]


class EditPrompt(Form):
    expected_version: Version
    instruction: str = Field(min_length=1)


class EditSchedule(Form):
    expected_version: Version
    enabled: bool | None = None
    at_local: time | None = Field(None, description="北京时间 HH:MM")
    retry_minutes: int | None = Field(None, ge=1, le=240)
    max_retries: int | None = Field(None, ge=0)


class StartRun(Form):
    preview: bool = False
    prompt_override: str | None = Field(None, min_length=1, description="仅供预览，临时替换模块提示词")

    @model_validator(mode="after")
    def draft(self):
        if self.prompt_override is not None and (not self.preview or not self.prompt_override.strip()):
            raise ValueError("draft_requires_preview")
        return self


class MarketRun(StartRun):
    sku: str | None = None
    region: Region | None = None


class NewsRun(StartRun):
    source_id: str | None = None
    backfill_days: int | None = Field(
        None, ge=1, le=3650, description="指定本次回溯天数，省略则自动增量"
    )


@admin.get("/agent-prompts", response_model=res.Items[res.AgentPrompt])
def prompts(conn: DB):
    return {"items": many(conn, "SELECT * FROM agent_prompt ORDER BY kind")}


@admin.get("/agent-prompts/{kind}", response_model=res.AgentPrompt)
def prompt(kind: Kind, conn: DB):
    return get(conn, "SELECT * FROM agent_prompt WHERE kind=%s", (kind,))


@admin.patch("/agent-prompts/{kind}", response_model=res.AgentPrompt)
def edit_prompt(kind: Kind, body: EditPrompt, conn: DB):
    lock(conn, "scheduler")
    old = get(conn, "SELECT * FROM agent_prompt WHERE kind=%s FOR UPDATE", (kind,))
    check(old, body.expected_version)
    value = body.instruction.strip()
    if not value:
        raise HTTPException(422, "instruction_required")
    if value == old["instruction"]:
        return old
    row = get(
        conn,
        """UPDATE agent_prompt SET instruction=%s, version=version+1, updated=now()
                      WHERE kind=%s RETURNING *""",
        (value, kind),
    )
    conn.execute(
        """UPDATE run SET state='cancelled',finished=now(),lease=NULL,deadline=NULL,
                    result='{"reason":"configuration_changed"}'
                    WHERE kind=%s AND state IN ('queued','running')""",
        (kind,),
    )
    return row


@admin.get("/fx-schedule", response_model=res.FXSchedule)
def fx_schedule(conn: DB):
    return get(conn, "SELECT * FROM fx_schedule WHERE id")


@admin.patch("/fx-schedule", response_model=res.FXSchedule)
def edit_fx_schedule(body: EditSchedule, conn: DB):
    lock(conn, "scheduler")
    old = get(conn, "SELECT * FROM fx_schedule WHERE id FOR UPDATE")
    check(old, body.expected_version)
    row = {**old, **body.model_dump(exclude_none=True, exclude={"expected_version"})}
    if row["at_local"].tzinfo:
        raise HTTPException(422, "expected_beijing_clock")
    if row == old:
        return old
    day = today()
    if row["last_day"] == day:
        day += timedelta(days=1)
    row["due"] = fx.at(day, row["at_local"]) if row["enabled"] else None
    return get(
        conn,
        """UPDATE fx_schedule SET enabled=%(enabled)s,at_local=%(at_local)s,
          retry_minutes=%(retry_minutes)s,max_retries=%(max_retries)s,misses=0,due=%(due)s,
          version=version+1 WHERE id RETURNING *""",
        row,
    )


def save(conn, ident, body, create=False):
    if body.kind != "search" and (not body.url or body.url.scheme != "https"):
        raise HTTPException(422, "https_url_required")
    if body.kind == "search" and not body.instruction.strip():
        raise HTTPException(422, "search_instruction_required")
    values = {"id": ident, **body.model_dump(mode="json")}
    if create:
        return get(
            conn,
            """INSERT INTO news_source(id,name,kind,url,instruction,interval_minutes,enabled,backfill_days)
          VALUES(%(id)s,%(name)s,%(kind)s,%(url)s,%(instruction)s,%(interval_minutes)s,%(enabled)s,%(backfill_days)s) RETURNING *""",
            values,
        )
    return get(
        conn,
        """UPDATE news_source SET name=%(name)s,kind=%(kind)s,url=%(url)s,instruction=%(instruction)s,
        interval_minutes=%(interval_minutes)s,enabled=%(enabled)s,backfill_days=%(backfill_days)s,version=version+1,due=now() WHERE id=%(id)s RETURNING *""",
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


def enqueue(conn, kind, target, version, sku, preview, prompt_version, draft, backfill_days=None):
    args = (kind, target, version, sku, preview, prompt_version, draft)
    row = one(
        conn,
        """INSERT INTO run(kind,target,version,sku,preview,prompt_version,prompt_override,news_backfill_days)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
        ON CONFLICT DO NOTHING RETURNING id""",
        (*args, backfill_days),
    )
    if not row:
        row = get(
            conn,
            """SELECT id,news_backfill_days FROM run WHERE kind=%s AND target=%s AND version=%s
          AND sku IS NOT DISTINCT FROM %s AND preview=%s AND prompt_version=%s
          AND prompt_override IS NOT DISTINCT FROM %s AND state IN ('queued','running')""",
            args,
        )
        if backfill_days is not None and backfill_days != row["news_backfill_days"]:
            raise HTTPException(409, "news_collection_in_progress")
    return row["id"]


def schedule(
    conn, kind, target=None, sku=None, preview=False, due_only=False, draft=None, backfill_days=None
):
    lock(conn, "scheduler")
    version = prompt(kind, conn)["version"]
    if kind == "fx":
        entry = get(conn, "SELECT *,due<=now() AS ready FROM fx_schedule WHERE id FOR UPDATE")
        if due_only and not entry["ready"]:
            return {"job_id": None, "job_ids": []}
        day = today()
        ident = enqueue(conn, kind, day.isoformat(), entry["version"], None, preview, version, draft)
        if due_only:
            conn.execute(
                """UPDATE fx_schedule SET due=%s,
                misses=CASE WHEN (due AT TIME ZONE 'Asia/Shanghai')::date < %s THEN 0 ELSE misses END WHERE id""",
                (fx.at(day + timedelta(days=1), entry["at_local"]), day),
            )
        return {"job_id": ident, "job_ids": [ident]}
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
            ids.append(
                enqueue(
                    conn,
                    kind,
                    entry["target"],
                    entry["version"],
                    name,
                    preview,
                    version,
                    draft,
                    backfill_days,
                )
            )
        if due_only:
            table, primary = ("market_rule", "region") if kind == "market" else ("news_source", "id")
            conn.execute(
                f"UPDATE {table} SET due=now()+ interval '1 minute'*interval_minutes WHERE {primary}=%s",
                (entry["target"],),
            )
    if not ids and not due_only:
        raise HTTPException(409, "no_enabled_target_or_rule")
    return {"job_id": ids[0] if ids else None, "job_ids": ids}


@admin.post("/fx-runs", status_code=202, response_model=res.Submitted)
def start_fx(body: StartRun, conn: DB):
    return schedule(conn, "fx", preview=body.preview, draft=body.prompt_override)


@admin.post("/market-runs", status_code=202, response_model=res.Submitted)
def start_market(body: MarketRun, conn: DB):
    return schedule(conn, "market", body.region, body.sku, body.preview, draft=body.prompt_override)


@admin.post("/news-runs", status_code=202, response_model=res.Submitted)
def start_news(body: NewsRun, conn: DB):
    return schedule(
        conn,
        "news",
        body.source_id,
        preview=body.preview,
        draft=body.prompt_override,
        backfill_days=body.backfill_days,
    )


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
    if job["state"] != "failed" and not (
        job["kind"] == "news" and job["result"].get("outcome") == "partial"
    ):
        raise HTTPException(409, "failed_run_required")
    return schedule(
        conn,
        job["kind"],
        job["target"],
        job["sku"],
        job["preview"],
        draft=job["prompt_override"],
        backfill_days=job["news_backfill_days"],
    )
