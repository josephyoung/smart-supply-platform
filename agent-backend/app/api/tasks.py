from datetime import date, time, timedelta
from typing import Literal
from uuid import UUID

from fastapi import HTTPException
from pydantic import Field, HttpUrl, model_validator

from app import contracts as res
from app.agents import usage
from app.auth.dependencies import Current, admin_router
from app.domain import fx
from app.domain.prices import Region
from app.jobs.scheduling import cancel_active, health, schedule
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
    today,
)

admin = admin_router()


class Source(Form):
    name: Text
    kind: Literal["rss", "page", "search"]
    url: HttpUrl | None = None
    instruction: str = Field(max_length=3000, default="")
    interval_minutes: int = Field(default=120, ge=1, le=43200)
    enabled: bool = True
    # Keep the legacy form value for existing clients. Only NewsRun may request a backfill.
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


class EditCollectionSettings(Form):
    expected_version: Version
    scheduler_enabled: bool | None = Field(
        None, description="关闭后不再扫描定时任务，保留人工采集及其必要的汇率查询。"
    )
    token_budget: int | None = Field(
        None,
        gt=0,
        le=9223372036854775807,
        description="每批模型 Token 预算，按已报告用量在回合间生效。传 null 恢复部署配置。",
    )


@admin.get("/collection-settings", response_model=res.CollectionSettings)
def collection_settings(conn: DB):
    return get(conn, "SELECT * FROM collection_settings WHERE id")


@admin.patch("/collection-settings", response_model=res.CollectionSettings)
def edit_collection_settings(body: EditCollectionSettings, conn: DB):
    lock(conn, "scheduler")
    old = get(conn, "SELECT * FROM collection_settings WHERE id FOR UPDATE")
    check(old, body.expected_version)
    enabled = old["scheduler_enabled"] if body.scheduler_enabled is None else body.scheduler_enabled
    budget = body.token_budget if "token_budget" in body.model_fields_set else old["token_budget"]
    if (enabled, budget) == (old["scheduler_enabled"], old["token_budget"]):
        return old
    return get(
        conn,
        """UPDATE collection_settings SET scheduler_enabled=%s,token_budget=%s,
        version=version+1 WHERE id RETURNING *""",
        (enabled, budget),
    )


@admin.get("/collection-health", response_model=res.CollectionHealth)
def collection_health(conn: DB):
    """仅查询采集进程和到期情况。queue_only 只处理已入队任务及相关换算。"""
    return health(conn)


@admin.get("/agent-usage", response_model=res.AgentUsage)
def agent_usage(conn: DB, day: date | None = None):
    """按北京时间汇总已有的 Pi 计量。合批调用按唯一计量标识去重。"""
    return usage.daily(conn, day or today())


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
        """UPDATE agent_prompt SET instruction=%s, version=version+1, scan_version=version+1, updated=now()
                      WHERE kind=%s RETURNING *""",
        (value, kind),
    )
    cancel_active(conn, kind)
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
    cancel_active(conn, "fx")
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
    cancel_active(conn, "news", ident)
    return get(
        conn,
        """UPDATE news_source SET
        scan_version=CASE WHEN (name,kind,url,instruction) IS DISTINCT FROM
            (%(name)s,%(kind)s,%(url)s,%(instruction)s)
            THEN version+1 ELSE scan_version END,
        name=%(name)s,kind=%(kind)s,url=%(url)s,instruction=%(instruction)s,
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
def update_source(ident: str, body: EditSource, conn: DB, actor: Current):
    if body.model_fields_set & {"enabled", "interval_minutes"}:
        actor.require("collection.schedule")
    old = get(conn, "SELECT * FROM news_source WHERE id=%s FOR UPDATE", (ident,))
    check(old, body.expected_version)
    values = {k: old[k] for k in Source.model_fields}
    values.update(body.model_dump(exclude_unset=True, exclude={"expected_version"}))
    incoming = Source(**values)
    if all(value == old[key] for key, value in incoming.model_dump(mode="json").items()):
        return old
    return save(conn, ident, incoming)


@admin.delete("/news-sources/{ident}", response_model=res.Deleted)
def delete_source(ident: str, expected_version: Version, conn: DB):
    check(get(conn, "SELECT * FROM news_source WHERE id=%s FOR UPDATE", (ident,)), expected_version)
    cancel_active(conn, "news", ident)
    conn.execute("DELETE FROM news_source WHERE id=%s", (ident,))
    return {"deleted": True}


@admin.post("/fx-runs", status_code=202, response_model=res.Submitted)
def start_fx(body: StartRun, conn: DB, actor: Current):
    if body.prompt_override:
        actor.require("collection.prompts")
    return schedule(conn, "fx", preview=body.preview, draft=body.prompt_override)


@admin.post("/market-runs", status_code=202, response_model=res.Submitted)
def start_market(body: MarketRun, conn: DB, actor: Current):
    if body.prompt_override:
        actor.require("collection.prompts")
    return schedule(conn, "market", body.region, body.sku, body.preview, draft=body.prompt_override)


@admin.post("/news-runs", status_code=202, response_model=res.Submitted)
def start_news(body: NewsRun, conn: DB, actor: Current):
    if body.prompt_override:
        actor.require("collection.prompts")
    return schedule(
        conn,
        "news",
        body.source_id,
        preview=body.preview,
        draft=body.prompt_override,
        backfill_days=body.backfill_days,
    )


def run_view(row):
    """The console expects a status code. Keep Pi's notes in a separate field."""
    if row["kind"] != "news":
        return row
    data = dict(row["result"] or {})
    if row.get("news_retry_of"):
        data["retry_of"] = str(row["news_retry_of"])
    if not data:
        return row
    data["pending_count"] = len(data.get("unresolved") or [])
    data["has_continuation"] = bool((data.get("continuation") or "").strip())
    if data.get("error_code") == "search_rate_limited" or data.get("reason") == "search_rate_limited":
        data["reason"] = "rate_limited"
    elif data.get("outcome") == "partial":
        if data.get("reason") and not data.get("error_code") and data["reason"] != "incomplete_scan":
            data.setdefault("agent_reason", data["reason"])
        # Preserve technical failures that the existing console can describe.
        cause = data.get("error_code") or data.get("repair_error")
        if data.get("continuation_stopped") == "token_budget_exhausted":
            data["reason"] = "token_budget_reached"
        elif cause in (
            "agent_timeout",
            "rate_limited",
            "missing_model_configuration",
            "install_pi_runtime",
        ):
            data["reason"] = cause
        else:
            data["reason"] = "incomplete_scan"
    return {**row, "result": data}


def visible_run(row, actor: Current):
    # The retry path still needs the complete original record for authorization.
    view = run_view(row)
    if "collection.prompts" not in actor.permissions:
        view["prompt_override"] = None
    if "collection.usage" not in actor.permissions:
        result = view["result"]
        while isinstance(result, dict):
            result.pop("usage", None)
            result = result.get("prior_attempt")
    return view


@admin.get("/runs", response_model=res.Items[res.Run])
def runs(conn: DB, actor: Current, offset: Offset = 0, limit: Limit = 50):
    rows = many(
        conn, "SELECT * FROM run ORDER BY created DESC,id DESC LIMIT %s OFFSET %s", (limit, offset)
    )
    return {"items": [visible_run(row, actor) for row in rows]}


@admin.get("/runs/{ident}", response_model=res.Run)
def status(ident: UUID, conn: DB, actor: Current):
    return visible_run(get(conn, "SELECT * FROM run WHERE id=%s", (ident,)), actor)


@admin.post("/runs/{ident}/retry", status_code=202, response_model=res.Submitted)
def retry(ident: UUID, conn: DB, actor: Current):
    job = run_view(get(conn, "SELECT * FROM run WHERE id=%s", (ident,)))
    if job["prompt_override"]:
        actor.require("collection.prompts")
    if job["state"] != "failed" and not (
        job["state"] == "done"
        and (
            job["result"].get("outcome") == "partial"
            or (job["kind"] in ("fx", "market") and job["result"].get("status") == "missing")
        )
    ):
        raise HTTPException(409, "failed_run_required")
    retry_of = None
    if job["kind"] == "news" and job["result"].get("window"):
        # The cursor and evidence are meaningful only for the original source and scope.
        lock(conn, "scheduler")
        source = get(
            conn, "SELECT scan_version FROM news_source WHERE id=%s FOR SHARE", (job["target"],)
        )
        prompt = get(conn, "SELECT scan_version FROM agent_prompt WHERE kind='news' FOR SHARE")
        if source["scan_version"] > job["version"] or prompt["scan_version"] > job["prompt_version"]:
            raise HTTPException(409, "configuration_changed")
        retry_of = ident
    return schedule(
        conn,
        job["kind"],
        job["target"],
        job["sku"],
        job["preview"],
        draft=job["prompt_override"],
        backfill_days=job["news_backfill_days"],
        retry_of=retry_of,
    )
