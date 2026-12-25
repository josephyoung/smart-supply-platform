"""FastAPI integration shared by every administrative resource."""

import os
from contextlib import asynccontextmanager
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.routing import APIRoute
from fastapi.security import APIKeyCookie

from app.storage.db import DB, lock

from . import audit
from .permissions import POLICIES
from .schemas import Error
from .sessions import Principal, resolve
from .settings import Settings

ERRORS = {
    401: {"model": Error, "description": "会话无效或凭据错误"},
    403: {"model": Error, "description": "请求来源或权限校验未通过"},
    503: {
        "model": Error,
        "description": "数据库连接不可用 database_unavailable，或迁移未就绪 service_unavailable",
    },
}
FORM_ERRORS = {
    404: {"model": Error, "description": "对象不存在 record_not_found"},
    409: {"model": Error, "description": "版本冲突、重名、角色仍有关联或触发超级管理员保护"},
    422: {"model": Error, "description": "请求参数无效、原密码错误或角色及权限不存在"},
}


@asynccontextmanager
async def lifespan(app):
    if not os.getenv("SUPPLY_DSN", "").strip():
        raise ValueError("SUPPLY_DSN is required for the API")
    app.state.auth = Settings.load()
    if app.openapi_schema:
        app.openapi_schema["components"]["securitySchemes"]["AdminSession"]["name"] = (
            app.state.auth.cookie_name
        )
    yield


async def console_headers(request: Request, call_next):
    if request.scope["path"] != "/session" and not request.scope["path"].startswith("/admin/"):
        return await call_next(request)
    request.state.request_id = uuid4()
    request.state.client_ip = request.app.state.auth.client_ip(request)
    try:
        response = await call_next(request)
    except Exception:
        if hasattr(request.state, "policy"):
            await run_in_threadpool(audit.failed_operation, request, 500)
        raise
    if response.status_code >= 400 and hasattr(request.state, "policy"):
        await run_in_threadpool(audit.failed_operation, request, response.status_code)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Request-ID"] = str(request.state.request_id)
    return response


class SessionCookie(APIKeyCookie):
    async def __call__(self, request: Request):
        return request.cookies.get(request.app.state.auth.cookie_name)


cookie = SessionCookie(
    name="__Host-supply",
    scheme_name="AdminSession",
    auto_error=False,
    description="通过 POST /session 获取的 HttpOnly Cookie，本地 HTTP 使用独立名称。",
)


async def source(request: Request):
    request.app.state.auth.check(request)


def current(request: Request, token: Annotated[str | None, Depends(cookie)], conn: DB) -> Principal:
    policy = getattr(request.state, "policy", None)
    if (
        policy
        and request.method != "GET"
        and policy.action.partition(".")[0] in {"roles", "users", "sessions", "account"}
    ):
        # Re-read the operator's grants *after* waiting for any preceding RBAC change.
        lock(conn, "admin:rbac")
    principal = resolve(conn, token)
    request.state.actor = principal
    return principal


Current = Annotated[Principal, Depends(current)]


def authorize(request: Request, actor: Current, conn: DB):
    policy = getattr(request.state, "policy", None)
    if not policy:
        raise HTTPException(403, "forbidden")
    actor.require(*policy.requires)
    request.state.transaction = conn


class AdminRoute(APIRoute):
    """Bind a declared policy and record successful writes before the DB dependency commits."""

    def get_route_handler(self):
        (method,) = self.methods
        key = f"{method} {self.path}"
        policy = POLICIES.get(key)
        if not policy:
            raise RuntimeError(f"Missing management policy: {key}")
        self.openapi_extra = {
            **(self.openapi_extra or {}),
            "x-permissions": list(policy.requires),
            "x-conditional-permissions": policy.conditional,
            "x-action": policy.action,
        }
        handler = super().get_route_handler()

        async def guarded(request: Request):
            request.state.policy = policy
            if not request.cookies.get(request.app.state.auth.cookie_name):
                raise HTTPException(401, "admin_required")
            await source(request)
            response = await handler(request)
            if method != "GET" and response.status_code < 400:
                await run_in_threadpool(
                    audit.operation, request.state.transaction, request, response.status_code, response
                )
            return response

        return guarded


def admin_router(*, forms=False):
    return APIRouter(
        route_class=AdminRoute,
        dependencies=[Depends(authorize)],
        responses={**ERRORS, **(FORM_ERRORS if forms else {})},
    )
