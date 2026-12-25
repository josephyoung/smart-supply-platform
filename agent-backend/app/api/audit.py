"""Read-only audit queries and online session administration."""

from ipaddress import IPv4Address, IPv6Address
from typing import Annotated, Literal
from uuid import UUID

from fastapi import HTTPException, Path
from pydantic import AwareDatetime

from app.auth import accounts
from app.auth import schemas as res
from app.auth.dependencies import Current, admin_router
from app.contracts import Page
from app.storage.db import DB, Limit, Offset, get

admin = admin_router(forms=True)


def log_filters(username, start, end):
    if start and end and start >= end:
        raise HTTPException(422, "invalid_time_range")
    filters = {}
    if username:
        filters["strpos(lower(username),lower(%s))>0"] = username
    if start:
        filters["created_at>=%s"] = start
    if end:
        filters["created_at<%s"] = end
    return filters


@admin.get(
    "/logs/login", response_model=Page[res.LoginEvent], summary="登录与退出记录，时间范围左闭右开"
)
def login_log(
    conn: DB,
    username: res.Search | None = None,
    success: bool | None = None,
    ip_address: IPv4Address | IPv6Address | None = None,
    event: Literal["login", "logout"] | None = None,
    start: AwareDatetime | None = None,
    end: AwareDatetime | None = None,
    offset: Offset = 0,
    limit: Limit = 50,
):
    filters = log_filters(username, start, end)
    if success is not None:
        filters["success=%s"] = success
    if ip_address:
        filters["ip_address=%s"] = ip_address
    if event:
        filters["event=%s"] = event
    return accounts.page(
        conn,
        """SELECT id,user_id,username,host(ip_address) AS ip_address,user_agent,
        event,success,failure_reason,created_at FROM admin_login_log""",
        "admin_login_log",
        filters,
        offset,
        limit,
        "created_at DESC,id DESC",
    )


OPERATION = """SELECT id,user_id,username,module,action,resource_type,resource_id,method,path,result,
        status_code,host(ip_address) AS ip_address,request_id,created_at FROM admin_operation_log"""


@admin.get(
    "/logs/operations", response_model=Page[res.Operation], summary="查询管理操作记录，时间范围左闭右开"
)
def operations(
    conn: DB,
    username: res.Search | None = None,
    module: res.Search | None = None,
    action: res.Search | None = None,
    result: Literal["success", "failed", "denied"] | None = None,
    start: AwareDatetime | None = None,
    end: AwareDatetime | None = None,
    offset: Offset = 0,
    limit: Limit = 50,
):
    filters = log_filters(username, start, end)
    if module:
        filters["module=%s"] = module
    if action:
        filters["action=%s"] = action
    if result:
        filters["result=%s"] = result
    return accounts.page(
        conn, OPERATION, "admin_operation_log", filters, offset, limit, "created_at DESC,id DESC"
    )


@admin.get("/logs/operations/{id}", response_model=res.Operation, summary="按记录 ID 查询管理操作")
def operation(id: Annotated[int, Path(gt=0, le=9223372036854775807)], conn: DB):
    return get(conn, OPERATION + " WHERE id=%s", (id,))


@admin.get("/sessions", response_model=Page[res.Online], summary="查看尚未撤销且未过期的会话")
def online(
    actor: Current, conn: DB, username: res.Search | None = None, offset: Offset = 0, limit: Limit = 50
):
    match = " AND strpos(lower(u.username),lower(%s))>0" if username else ""
    args = (username,) if username else ()
    source = (
        """ FROM admin_session s JOIN admin_user u ON u.id=s.user_id
        WHERE u.enabled AND s.revoked_at IS NULL AND s.expires_at>now()"""
        + match
    )
    total = get(conn, "SELECT count(*) AS n" + source, args)["n"]
    rows = conn.execute(
        """SELECT s.id,s.user_id,u.username,s.created_at,s.expires_at,s.last_active_at,
        host(s.ip_address) AS ip_address,s.user_agent,(s.id=%s) AS current"""
        + source
        + " ORDER BY s.last_active_at DESC,s.id LIMIT %s OFFSET %s",
        (actor.session_id, *args, limit, offset),
    ).fetchall()
    return {"items": rows, "total": total}


@admin.delete("/sessions/{id}", status_code=204, summary="撤销指定在线会话")
def revoke(id: UUID, actor: Current, conn: DB):
    row = get(conn, "SELECT user_id FROM admin_session WHERE id=%s", (id,))
    accounts.target(conn, actor, row["user_id"])
    conn.execute("UPDATE admin_session SET revoked_at=now() WHERE id=%s AND revoked_at IS NULL", (id,))
