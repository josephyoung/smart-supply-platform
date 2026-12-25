"""Shared administrator and role operations for HTTP and local maintenance commands."""

from fastapi import HTTPException
from pydantic import SecretStr

from app.storage.db import check, get, many, one

from .passwords import hash_password
from .sessions import Principal, revoke_all

USER_SELECT = """SELECT u.id,u.username,u.display_name,u.enabled,u.version,u.last_login_at,
    host(u.last_login_ip) AS last_login_ip,u.created_at,u.updated_at,u.password_changed_at,
    coalesce((SELECT jsonb_agg(jsonb_build_object('id',r.id,'name',r.name,'code',r.code,'enabled',r.enabled)
      ORDER BY r.id) FROM admin_user_role ur JOIN admin_role r ON ur.role_id=r.id
      WHERE ur.user_id=u.id),'[]') AS roles,
    (SELECT count(*) FROM admin_session s WHERE s.user_id=u.id AND s.revoked_at IS NULL
        AND s.expires_at>now() AND u.enabled) AS active_sessions
    FROM admin_user u"""

ROLE_SELECT = """SELECT r.*,
     ARRAY(SELECT p.code FROM admin_role_permission rp JOIN admin_permission p ON rp.permission_id=p.id
           WHERE rp.role_id=r.id ORDER BY p.code) AS permissions,
     (SELECT count(*) FROM admin_user_role ur WHERE ur.role_id=r.id) AS user_count
     FROM admin_role r"""


def page(conn, select, table, filters, offset, limit, order):
    """All SQL fragments are internal constants. Only filter values come from callers."""
    where = " WHERE " + " AND ".join(filters) if filters else ""
    values = tuple(filters.values())
    total = get(conn, "SELECT count(*) AS n FROM " + table + where, values)["n"]
    rows = many(
        conn, select + where + " ORDER BY " + order + " LIMIT %s OFFSET %s", (*values, limit, offset)
    )
    return {"items": rows, "total": total}


def user(conn, user_id):
    return get(conn, USER_SELECT + " WHERE u.id=%s", (user_id,))


def role(conn, role_id):
    return get(conn, ROLE_SELECT + " WHERE r.id=%s", (role_id,))


def ensure_admin(conn):
    if not one(
        conn,
        """SELECT 1 FROM admin_user u JOIN admin_user_role ur ON u.id=ur.user_id
               JOIN admin_role r ON r.id=ur.role_id
               WHERE r.code='super_admin' AND r.enabled AND u.enabled LIMIT 1""",
    ):
        raise HTTPException(409, "last_super_admin")


def check_roles(conn, actor: Principal, role_ids):
    ids = set(role_ids)
    roles = many(conn, ROLE_SELECT + " WHERE r.id=ANY(%s)", (list(ids),))
    if len(roles) != len(ids):
        raise HTTPException(422, "unknown_role")
    if not actor.super_admin:
        for item in roles:
            if item["code"] == "super_admin":
                raise HTTPException(403, "forbidden")
            # Disabled roles also count here. Re-enabling must not enable indirect grants.
            actor.require(*item["permissions"])


def target(conn, actor: Principal, user_id, version=None):
    row = user(conn, user_id)
    if not actor.super_admin:
        check_roles(conn, actor, [r["id"] for r in row["roles"]])
    if version is not None:
        check(row, version)
    return row


def create(conn, username, display_name, password: SecretStr, enabled, role_ids):
    row = one(
        conn,
        """INSERT INTO admin_user(username,display_name,password_hash,enabled)
           VALUES (%s,%s,%s,%s) ON CONFLICT(username) DO NOTHING RETURNING id""",
        (username, display_name, hash_password(password.get_secret_value()), enabled),
    )
    if not row:
        raise HTTPException(409, "username_exists")
    assign(conn, row["id"], role_ids)
    return row["id"]


def assign(conn, user_id, role_ids):
    conn.execute("DELETE FROM admin_user_role WHERE user_id=%s", (user_id,))
    conn.execute(
        """INSERT INTO admin_user_role(user_id,role_id)
        SELECT %s,unnest(%s::bigint[])""",
        (user_id, sorted(set(role_ids))),
    )


def replace_roles(conn, actor, user_id, body):
    target(conn, actor, user_id, body.expected_version)
    if not actor.super_admin and actor.id == user_id:
        raise HTTPException(403, "forbidden")
    check_roles(conn, actor, body.role_ids)
    assign(conn, user_id, body.role_ids)
    conn.execute("UPDATE admin_user SET updated_at=now(),version=version+1 WHERE id=%s", (user_id,))
    ensure_admin(conn)


def edit_user(conn, user_id, display_name=None, enabled=None):
    get(
        conn,
        """UPDATE admin_user SET display_name=coalesce(%s,display_name),enabled=coalesce(%s,enabled),
       updated_at=now(),version=version+1 WHERE id=%s RETURNING id""",
        (display_name, enabled, user_id),
    )
    if enabled is False:
        ensure_admin(conn)
        revoke_all(conn, user_id)


def reset_password(conn, user_id, password: SecretStr):
    hashed = hash_password(password.get_secret_value())
    row = get(
        conn,
        """UPDATE admin_user SET password_hash=%s,password_changed_at=clock_timestamp(),
          updated_at=clock_timestamp(),version=version+1 WHERE id=%s RETURNING username""",
        (hashed, user_id),
    )
    revoke_all(conn, user_id)
    conn.execute("DELETE FROM admin_login_attempt WHERE username=%s", (row["username"],))


def editable_role(conn, actor, role_id, version):
    row = role(conn, role_id)
    if row["code"] == "super_admin":
        raise HTTPException(409, "system_role_protected")
    if not actor.super_admin:
        actor.require(*row["permissions"])
    check(row, version)
    return row


def assign_permissions(conn, actor, role_id, permissions):
    codes = sorted(set(permissions))
    ids = many(conn, "SELECT id FROM admin_permission WHERE code=ANY(%s)", (codes,))
    if len(ids) != len(codes):
        raise HTTPException(422, "unknown_permission")
    actor.require(*codes)
    conn.execute("DELETE FROM admin_role_permission WHERE role_id=%s", (role_id,))
    conn.execute(
        """INSERT INTO admin_role_permission(role_id,permission_id)
        SELECT %s,unnest(%s::bigint[])""",
        (role_id, [row["id"] for row in ids]),
    )
