"""Local operator commands. Passwords are read only from an interactive terminal."""

import argparse
import getpass
import sys
import warnings

import psycopg
from fastapi import HTTPException
from pydantic import TypeAdapter, ValidationError

from app.storage.db import db, get, lock, many

from . import accounts
from .audit import cli_event
from .schemas import NewPassword, Username
from .sessions import revoke_all
from .settings import positive

COMMANDS = (
    "create-superuser",
    "list-users",
    "reset-password",
    "disable-user",
    "enable-user",
    "revoke-sessions",
    "cleanup-sessions",
    "cleanup-logs",
)


def password():
    if not sys.stdin.isatty():
        raise ValueError("请使用交互式终端输入密码")
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        first = getpass.getpass("新密码（15 至 512 个字符）: ")
        if first != getpass.getpass("再次输入: "):
            raise ValueError("两次密码输入不一致")
        return TypeAdapter(NewPassword).validate_python(first)


def cleanup(conn, command):
    if command == "cleanup-sessions":
        n = conn.execute(
            "DELETE FROM admin_session WHERE expires_at<=now() OR revoked_at IS NOT NULL"
        ).rowcount
        n += conn.execute(
            "DELETE FROM admin_login_attempt WHERE attempted_at<now()-make_interval(secs=>%s)",
            (positive("SUPPLY_LOGIN_WINDOW_SECONDS", 60),),
        ).rowcount
        return n
    days = positive("SUPPLY_AUDIT_RETENTION_DAYS", 180)
    return sum(
        conn.execute(
            "DELETE FROM " + table + " WHERE created_at<now()-make_interval(days=>%s)", (days,)
        ).rowcount
        for table in ("admin_login_log", "admin_operation_log")
    )


def execute(conn, command, username=None, secret=None):
    if command == "list-users":
        for row in many(conn, accounts.USER_SELECT + " ORDER BY u.id"):
            print(
                row["id"],
                row["username"],
                "启用" if row["enabled"] else "停用",
                ",".join(r["code"] for r in row["roles"]),
            )
        return
    if command in ("cleanup-sessions", "cleanup-logs"):
        count = cleanup(conn, command)
        cli_event(conn, command)
        return f"清理 {count} 条"
    lock(conn, "admin:rbac")
    if command == "create-superuser":
        role = get(conn, "SELECT id FROM admin_role WHERE code='super_admin'")
        user_id = accounts.create(conn, username, username, secret, True, [role["id"]])
    else:
        user_id = get(conn, "SELECT id FROM admin_user WHERE username=%s", (username,))["id"]
        if command == "reset-password":
            accounts.reset_password(conn, user_id, secret)
        elif command in ("disable-user", "enable-user"):
            accounts.edit_user(conn, user_id, enabled=command == "enable-user")
        elif command == "revoke-sessions":
            revoke_all(conn, user_id)
    cli_event(conn, command, user_id)
    return f"{command} 已完成，账号 ID {user_id}"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for command in COMMANDS:
        child = sub.add_parser(command)
        if command not in ("list-users", "cleanup-sessions", "cleanup-logs"):
            child.add_argument("username")
    args = parser.parse_args()
    try:
        name = (
            TypeAdapter(Username).validate_python(args.username) if hasattr(args, "username") else None
        )
        secret = password() if args.command in ("create-superuser", "reset-password") else None
        with db() as conn:
            result = execute(conn, args.command, name, secret)
        if result:
            print(result)
    except HTTPException as exc:
        parser.error(str(exc.detail))
    except (ValidationError, ValueError, getpass.GetPassWarning):
        parser.error("请检查用户名、密码长度、两次输入是否一致、终端和配置")
    except (psycopg.Error, KeyError):
        parser.error("请检查本地数据库连接和迁移状态")


if __name__ == "__main__":
    main()
