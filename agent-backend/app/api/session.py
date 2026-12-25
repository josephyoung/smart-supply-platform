"""Session contracts used by the existing same-origin console."""

from fastapi import APIRouter, Depends, HTTPException, Request, Response

from app.auth import accounts, sessions
from app.auth import schemas as res
from app.auth.dependencies import ERRORS, FORM_ERRORS, Current, admin_router, source
from app.auth.passwords import verify
from app.storage.db import DB, get

router = APIRouter(dependencies=[Depends(source)], responses={**ERRORS, 422: FORM_ERRORS[422]})
admin = admin_router(forms=True)


@router.post(
    "/session",
    status_code=204,
    summary="管理员登录",
    responses={
        429: {
            "model": res.Error,
            "description": "尝试过多，按 Retry-After 秒数重试",
            "headers": {"Retry-After": {"schema": {"type": "integer"}}},
        },
        204: {
            "description": "登录成功，签发 HttpOnly 会话 Cookie",
            "headers": {"Set-Cookie": {"schema": {"type": "string"}}},
        },
    },
)
def sign_in(body: res.Login, request: Request, response: Response):
    if request.headers.get("content-type", "").partition(";")[0].strip().lower() != "application/json":
        raise HTTPException(422, "invalid_request")
    token = sessions.login(request, body)
    request.app.state.auth.cookie(response, token)


@router.get("/session", response_model=res.Name, summary="检查登录状态")
def check_session(actor: Current):
    return {"username": actor.username}


@router.delete("/session", status_code=204, summary="撤销当前会话并清除 Cookie，可重复调用")
def sign_out(request: Request, response: Response, conn: DB):
    sessions.logout(conn, request)
    request.app.state.auth.cookie(response, None)


@admin.get("/account", response_model=res.Profile, summary="当前账号的角色和有效权限")
def profile(actor: Current):
    return actor


@admin.put("/account/password", status_code=204, summary="修改自己的密码并退出所有设备")
def change_password(
    body: res.ChangePassword, actor: Current, request: Request, response: Response, conn: DB
):
    stored = get(conn, "SELECT password_hash FROM admin_user WHERE id=%s", (actor.id,))
    if not verify(body.current_password.get_secret_value(), stored["password_hash"])[0]:
        raise HTTPException(422, "current_password_invalid")
    accounts.reset_password(conn, actor.id, body.new_password)
    request.app.state.auth.cookie(response, None)
