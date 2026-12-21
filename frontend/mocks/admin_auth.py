"""仅供开发和测试环境。用此入口加载原 API，待后端实现 /session 后切回 app.main:app。"""

import os
import secrets
import sys
from pathlib import Path
from time import monotonic

from starlette.requests import Request
from starlette.responses import JSONResponse, Response

COOKIE = "supply_mock"
TTL = 8 * 3600


def mock_auth(app, username, password, token, *, test_origin=None):
    if not all((username, password, token)):
        raise ValueError("请配置 mock 账号、密码和开发令牌")
    sessions = {}
    failures = []

    def reply(status, detail=None):
        headers = {"Cache-Control": "no-store"}
        if detail:
            return JSONResponse({"detail": detail}, status, headers)
        return Response(status_code=status, headers=headers)

    async def session(request, sid):
        secure = request.url.scheme == "https"
        if request.method == "GET":
            if not sid:
                return reply(401, "admin_required")
            return JSONResponse({"username": username}, headers={"Cache-Control": "no-store"})
        if request.method == "DELETE":
            sessions.pop(sid, None)
            response = reply(204)
            response.delete_cookie(COOKIE, httponly=True, samesite="strict", secure=secure)
            return response
        if request.method != "POST":
            return reply(405)
        try:
            data = await request.json()
        except ValueError:
            return reply(422, "invalid_request")
        if not isinstance(data, dict):
            return reply(422, "invalid_request")
        account, secret = data.get("username"), data.get("password")
        if not isinstance(account, str) or not 1 <= len(account.strip()) <= 128:
            return reply(422, "invalid_request")
        if not isinstance(secret, str) or not 1 <= len(secret) <= 512:
            return reply(422, "invalid_request")
        now = monotonic()
        failures[:] = [t for t in failures if now - t < 60]
        if len(failures) >= 10:
            return reply(429, "too_many_attempts")
        if account.strip() != username or secret != password:
            failures.append(now)
            return reply(401, "invalid_credentials")
        sessions.pop(sid, None)
        for expired in [k for k, end in sessions.items() if end <= now]:
            del sessions[expired]
        key = secrets.token_urlsafe(32)
        sessions[key] = now + TTL
        response = reply(204)
        response.set_cookie(COOKIE, key, max_age=TTL, httponly=True, samesite="strict", secure=secure)
        return response

    async def mock(scope, receive, send):
        if scope["type"] != "http" or (
            scope["path"] != "/session" and not scope["path"].startswith("/admin/")
        ):
            return await app(scope, receive, send)
        request = Request(scope, receive)
        origin = request.headers.get("origin")
        site = f"{request.url.scheme}://{request.headers.get('host')}"
        if test_origin and (
            site != test_origin or (request.method not in {"GET", "HEAD"} and not origin)
        ):
            return await reply(403, "forbidden")(scope, receive, send)
        if (
            request.headers.get("x-requested-with") != "SupplyConsole"
            or request.headers.get("sec-fetch-site") == "cross-site"
            or (origin and origin != site)
        ):
            return await reply(403, "forbidden")(scope, receive, send)
        sid = request.cookies.get(COOKIE)
        if sessions.get(sid, 0) <= monotonic():
            sessions.pop(sid, None)
            sid = None
        if scope["path"] == "/session":
            response = await session(request, sid)
            return await response(scope, receive, send)
        if not sid:
            return await reply(401, "admin_required")(scope, receive, send)
        # 仅在 mock 内适配当前 FastAPI 的 Bearer 依赖，不把开发令牌返回给浏览器。
        headers = [(k, v) for k, v in scope["headers"] if k not in (b"authorization", b"cookie")]
        headers.append((b"authorization", b"Bearer " + token.encode()))
        await app({**scope, "headers": headers}, receive, send)

    return mock


if __name__ == "__main__":
    import uvicorn

    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "agent-backend"))
    from app.main import app

    token = secrets.token_urlsafe(32)
    os.environ["SUPPLY_ADMIN_TOKEN"] = token
    mock = mock_auth(app, os.environ["SUPPLY_MOCK_USERNAME"], os.environ["SUPPLY_MOCK_PASSWORD"], token)
    uvicorn.run(mock, host="127.0.0.1", port=8012, proxy_headers=False)
