"""Stateful console sessions. Only a digest of the random cookie is persisted."""

import hashlib
import secrets
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from fastapi import HTTPException, Request

from app.storage.db import db, lock, one

from .passwords import verify
from .schemas import Login


@dataclass(frozen=True)
class Principal:
    id: int
    username: str
    display_name: str
    created_at: datetime
    last_login_at: datetime | None
    roles: list[dict]
    permissions: list[str]
    session_id: UUID

    def require(self, *codes):
        if not set(codes).issubset(self.permissions):
            raise HTTPException(403, "forbidden")

    @property
    def super_admin(self):
        return any(r["code"] == "super_admin" for r in self.roles)


def digest(token: str | None):
    if not token or len(token) > 128 or not token.isascii():
        return None
    return hashlib.sha256(token.encode("ascii")).digest()


def resolve(conn, token: str | None) -> Principal:
    hashed = digest(token)
    if not hashed:
        raise HTTPException(401, "admin_required")
    row = one(
        conn,
        """SELECT u.id,u.username,u.display_name,u.created_at,u.last_login_at,
        s.id AS session_id, s.last_active_at < now() - interval '5 minutes' AS touch,
        coalesce((SELECT jsonb_agg(jsonb_build_object('id',r.id,'code',r.code,'name',r.name,
                 'enabled',r.enabled) ORDER BY r.id)
          FROM admin_user_role ur JOIN admin_role r ON r.id=ur.role_id
          WHERE ur.user_id=u.id AND r.enabled),'[]') AS roles,
        ARRAY(SELECT DISTINCT p.code FROM admin_user_role ur
          JOIN admin_role r ON r.id=ur.role_id AND r.enabled
          JOIN admin_role_permission rp ON rp.role_id=r.id
          JOIN admin_permission p ON p.id=rp.permission_id
          WHERE ur.user_id=u.id ORDER BY p.code) AS permissions
        FROM admin_session s JOIN admin_user u ON u.id=s.user_id
        WHERE s.token_digest=%s AND u.enabled AND s.revoked_at IS NULL AND s.expires_at>clock_timestamp()""",
        (hashed,),
    )
    if not row:
        raise HTTPException(401, "admin_required")
    if row.pop("touch"):
        conn.execute(
            """UPDATE admin_session SET last_active_at=now() WHERE id=%s
            AND last_active_at<now()-interval '5 minutes' AND revoked_at IS NULL""",
            (row["session_id"],),
        )
    return Principal(**row)


def revoke_all(conn, user_id):
    return conn.execute(
        """UPDATE admin_session SET revoked_at=now() WHERE user_id=%s
        AND revoked_at IS NULL AND expires_at>now()""",
        (user_id,),
    ).rowcount


def login_event(conn, request, user_id, username, reason=None, event="login"):
    conn.execute(
        """INSERT INTO admin_login_log(user_id,username,event,ip_address,user_agent,success,failure_reason)
        VALUES (%s,%s,%s,%s,%s,%s,%s)""",
        (user_id, username, event, request.state.client_ip, agent(request), reason is None, reason),
    )


def agent(request):
    return request.headers.get("user-agent", "").replace(chr(0), "")[:512]


def reserve(conn, username, client, settings):
    # Serialize matching names and addresses only for the short reservation transaction.
    lock(conn, "login:account:" + username)
    lock(conn, "login:ip:" + client)
    conn.execute(
        "DELETE FROM admin_login_attempt WHERE attempted_at <= clock_timestamp()-make_interval(secs=>%s)",
        (settings.window,),
    )
    limited = one(
        conn,
        """SELECT greatest(1,ceil(extract(epoch FROM
                max(oldest)+make_interval(secs=>%s)-clock_timestamp())))::int AS retry_after
        FROM (
          SELECT min(attempted_at) AS oldest FROM admin_login_attempt
          WHERE username=%s HAVING count(*) >= %s
          UNION ALL
          SELECT min(attempted_at) FROM admin_login_attempt
          WHERE client=%s HAVING count(*) >= %s
        ) AS limits HAVING count(*)>0""",
        (settings.window, username, settings.account_limit, client, settings.ip_limit),
    )
    if limited:
        return None, limited["retry_after"]
    slot = one(
        conn,
        "INSERT INTO admin_login_attempt(username,client) VALUES (%s,%s) RETURNING id",
        (username, client),
    )
    return slot["id"], None


def login(request: Request, credentials: Login) -> str:
    settings = request.app.state.auth
    username = credentials.username
    ip = request.state.client_ip
    with db() as conn:
        attempt, wait = reserve(conn, username, ip or "unknown", settings)
        if wait:
            login_event(conn, request, None, username, "rate_limited")
        else:
            row = one(
                conn, "SELECT id,password_hash,enabled FROM admin_user WHERE username=%s", (username,)
            )
    if wait:
        raise HTTPException(429, "too_many_attempts", headers={"Retry-After": str(wait)})
    # No connection or transaction is held while checking the password.
    ok, new_hash = verify(
        credentials.password.get_secret_value(), row["password_hash"] if row else None
    )
    with db() as conn:
        account = None
        if ok and row and row["enabled"]:
            # A concurrent reset or disable wins over validation of the old secret.
            account = one(
                conn,
                """UPDATE admin_user SET last_login_at=clock_timestamp(),last_login_ip=%s,
                password_hash=coalesce(%s,password_hash)
                WHERE id=%s AND enabled AND password_hash=%s RETURNING id""",
                (ip, new_hash, row["id"], row["password_hash"]),
            )
        if not account:
            failure = "disabled" if row and not row["enabled"] else "invalid_credentials"
            login_event(conn, request, row["id"] if row else None, username, failure)
        else:
            previous = digest(request.cookies.get(settings.cookie_name))
            if previous:
                conn.execute(
                    """UPDATE admin_session SET revoked_at=now()
                    WHERE token_digest=%s AND revoked_at IS NULL""",
                    (previous,),
                )
            token = secrets.token_urlsafe(32)
            conn.execute(
                """INSERT INTO admin_session(user_id,token_digest,expires_at,ip_address,user_agent)
                VALUES (%s,%s,clock_timestamp()+make_interval(secs=>%s),%s,%s)""",
                (account["id"], digest(token), settings.lifetime, ip, agent(request)),
            )
            conn.execute(
                "DELETE FROM admin_login_attempt WHERE username=%s AND id<=%s", (username, attempt)
            )
            login_event(conn, request, account["id"], username)
            return token
    # Commit denials and throttling independently of the HTTP exception.
    raise HTTPException(401, "invalid_credentials")


def logout(conn, request):
    token = digest(request.cookies.get(request.app.state.auth.cookie_name))
    if not token:
        return
    row = one(
        conn,
        """UPDATE admin_session s SET revoked_at=now() FROM admin_user u
              WHERE s.token_digest=%s AND u.id=s.user_id AND s.revoked_at IS NULL AND s.expires_at>now()
              RETURNING u.id,u.username""",
        (token,),
    )
    if row:
        login_event(conn, request, row["id"], row["username"], event="logout")
