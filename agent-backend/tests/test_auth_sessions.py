"""Local, real PostgreSQL and browser-cookie tests. No network providers or background jobs."""

import os
import secrets
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

import pytest
from conftest import ORIGIN
from fastapi import HTTPException
from pydantic import SecretStr

from app.auth import cli
from app.auth.sessions import digest
from app.auth.settings import Settings
from app.storage.db import db, get, many

COOKIE = "__Host-supply"


def signin(client, body):
    res = client.post("/session", json=body)
    assert res.status_code == 204 and not res.content, res.text
    return res


def test_session_lifecycle(browser, credentials):
    with browser() as a, browser() as b:
        assert a.get("/session").status_code == 401
        first = signin(a, credentials)
        assert first.headers["cache-control"] == "no-store"
        for field in ("HttpOnly", "SameSite=strict", "Secure", "Max-Age=28800", "Path=/"):
            assert field in first.headers["set-cookie"]
        assert "domain=" not in first.headers["set-cookie"].lower()
        old = a.cookies[COOKIE]
        signin(a, credentials)
        current = a.cookies[COOKIE]
        assert current != old
        assert a.get("/session").json() == {"username": "owner"}
        assert b.get("/session").status_code == 401
        b.cookies.set(COOKIE, old)
        assert b.get("/admin/products").status_code == 401
        assert b.delete("/session").status_code == 204
        with db() as conn:
            row = get(conn, "SELECT * FROM admin_session WHERE revoked_at IS NULL")
            assert bytes(row["token_digest"]) == digest(current)
            assert current not in str(row)
            conn.execute("UPDATE admin_session SET last_active_at=now()-interval '10 minutes'")
        me = a.get("/admin/account").json()
        assert me["roles"][0]["code"] == "super_admin" and len(me["permissions"]) == 39
        assert not ({"password_hash", "token_digest", "session_id"} & me.keys())
        with db() as conn:
            touched = get(conn, "SELECT last_active_at FROM admin_session WHERE revoked_at IS NULL")
            assert touched["last_active_at"] >= row["last_active_at"]
        assert a.get("/session").status_code == 200
        with db() as conn:
            assert touched == get(
                conn, "SELECT last_active_at FROM admin_session WHERE revoked_at IS NULL"
            )
        out = a.delete("/session")
        assert out.status_code == 204 and "Max-Age=0" in out.headers["set-cookie"]
        assert COOKIE not in a.cookies
        assert a.delete("/session").status_code == 204
        b.cookies.set(COOKIE, current)
        assert b.get("/session").status_code == 401
        signin(a, credentials)
        with db() as conn:
            conn.execute(
                "UPDATE admin_session SET created_at=now()-interval '9 hours',expires_at=now()-interval '1 second'"
            )
        assert a.get("/admin/products").status_code == 401
        assert a.delete("/session").status_code == 204
        with db() as conn:
            assert cli.cleanup(conn, "cleanup-sessions") > 0
            assert not many(conn, "SELECT id FROM admin_session")


def test_separate_api_process_and_restart(browser, credentials):
    with browser() as client:
        signin(client, credentials)
        cookie = client.cookies[COOKIE]
    # Independent interpreter, same isolated schema. No cookie in argv or log output.
    code = """
import sys
from fastapi.testclient import TestClient
from app.main import app
with TestClient(app, base_url=sys.argv[1], headers={'X-Requested-With':'SupplyConsole'}) as client:
    client.cookies.set('__Host-supply',sys.stdin.read())
    assert client.get('/session').json()=={'username':'owner'}
"""
    assert os.environ["PGOPTIONS"].startswith("-c search_path=case_")
    subprocess.run(
        [sys.executable, "-c", code, ORIGIN],
        input=cookie,
        text=True,
        capture_output=True,
        check=True,
        timeout=30,
    )
    with browser() as other:
        other.cookies.set(COOKIE, cookie)
        assert other.get("/admin/account").status_code == 200


def test_login_validation_and_secrets(browser, credentials):
    with browser() as client:
        marker = secrets.token_hex(15)
        for invalid in (
            {},
            {"username": "", "password": marker},
            {"username": "a" * 129, "password": marker},
            {"username": "a", "password": ""},
            {"username": 2, "password": marker},
            {"username": "a", "password": marker * 20},
            {"username": "a", "password": [marker]},
            {**credentials, "extra": marker},
            {"username": "\x00", "password": marker},
        ):
            res = client.post("/session", json=invalid)
            assert res.status_code == 422 and marker not in res.text
            assert credentials["password"] not in res.text
        bad = client.post(
            "/session", content='{"password":"' + marker, headers={"Content-Type": "application/json"}
        )
        assert bad.status_code == 422 and marker not in bad.text
        for user in ("owner", "不存在"):
            res = client.post("/session", json={"username": user, "password": marker})
            assert res.status_code == 401 and res.json() == {"detail": "invalid_credentials"}
            assert "set-cookie" not in res.headers
        signin(client, {**credentials, "username": " owner "})
        bad = client.post(
            "/admin/users",
            json={"username": "a", "password": marker, "display_name": "b", "unknown": marker},
        )
        assert bad.status_code == 422 and marker not in bad.text
        misplaced = client.post("/admin/products", json={"password": marker})
        assert misplaced.status_code == 422 and marker not in misplaced.text
        assert all("loc" in err and "input" not in err for err in misplaced.json()["detail"])
        assert client.get("/admin/users", params={"q": "abc\x00"}).status_code == 422
        assert (
            client.post(
                "/admin/users", json={"username": "a", "display_name": "b", "password": "a" * 14}
            ).status_code
            == 422
        )
        assert (
            client.put(
                "/admin/account/password", json={"current_password": marker, "new_password": marker}
            ).status_code
            == 422
        )
        assert client.get("/session").status_code == 200
        new = "  特殊密码☆!" + secrets.token_urlsafe(18) + " "
        saved = client.put(
            "/admin/account/password",
            json={"current_password": credentials["password"], "new_password": new},
        )
        assert saved.status_code == 204 and COOKIE not in client.cookies
        for password in (credentials["password"], new.strip()):
            assert (
                client.post("/session", json={"username": "owner", "password": password}).status_code
                == 401
            )
        signin(client, {"username": "owner", "password": new})
        with db() as conn:
            hashed = get(conn, "SELECT password_hash FROM admin_user")["password_hash"]
            assert hashed.startswith("$argon2id$") and new not in hashed
            logs = str(many(conn, "SELECT * FROM admin_login_log")) + str(
                many(conn, "SELECT * FROM admin_operation_log")
            )
            assert all(
                secret not in logs
                for secret in (new, marker, hashed, credentials["password"], client.cookies[COOKIE])
            )


def test_limit_transactions_and_expiry(browser, credentials, monkeypatch):
    monkeypatch.setenv("SUPPLY_LOGIN_ACCOUNT_LIMIT", "2")
    monkeypatch.setenv("SUPPLY_LOGIN_IP_LIMIT", "3")
    with browser() as a, browser(ip="192.0.2.4") as b:
        bad = {"username": "owner", "password": "wrong"}
        for c in (a, a):
            assert c.post("/session", json=bad).status_code == 401
        limited = b.post("/session", json=credentials)
        assert limited.status_code == 429 and int(limited.headers["retry-after"]) > 0
        assert a.post("/session", json={**bad, "username": "other"}).status_code == 401
        assert a.post("/session", json={**bad, "username": "other2"}).status_code == 429
        with db() as conn:
            assert len(many(conn, "SELECT id FROM admin_login_log WHERE NOT success")) == 5
            conn.execute("UPDATE admin_login_attempt SET attempted_at=now()-interval '2 minutes'")
        signin(a, credentials)
        assert (
            a.get("/admin/logs/login", params={"success": False, "ip_address": "192.0.2.4"}).json()[
                "total"
            ]
            == 1
        )


def test_parallel_login_reservations(browser, credentials, monkeypatch):
    monkeypatch.setenv("SUPPLY_LOGIN_ACCOUNT_LIMIT", "2")

    def try_once(_):
        with browser() as client:
            return client.post("/session", json={**credentials, "password": "wrong"}).status_code

    with ThreadPoolExecutor(max_workers=4) as pool:
        assert sorted(pool.map(try_once, range(4))) == [401, 401, 429, 429]


def test_origins_proxy_and_database_unavailable(api, browser, monkeypatch):
    for headers in (
        {"Origin": "https://wrong.example.test"},
        {"X-Requested-With": ""},
        {"Sec-Fetch-Site": "cross-site"},
    ):
        assert api.delete("/session", headers=headers).status_code == 403
        assert api.post("/admin/products", headers=headers, json={}).status_code == 403
    assert api.get("/session").status_code == 200
    del api.headers["Origin"]
    assert api.delete("/session").status_code == 403
    assert api.get("/session").status_code == 200
    api.headers["Origin"] = ORIGIN
    with browser() as b:
        b.headers["X-Forwarded-For"] = "192.0.2.77"
        b.post("/session", json={"username": "unknown", "password": "wrong"})
    with db() as conn:
        assert (
            get(conn, "SELECT host(ip_address) AS ip FROM admin_login_log WHERE username='unknown'")[
                "ip"
            ]
            == "127.0.0.1"
        )
    with db() as conn:
        conn.execute("ALTER TABLE admin_login_attempt RENAME TO not_migrated")
    pending = api.post("/session", json={"username": "someone", "password": secrets.token_urlsafe()})
    assert pending.status_code == 503 and pending.json() == {"detail": "service_unavailable"}
    # Deliberately unavailable loopback endpoint, never the working DSN.
    monkeypatch.setenv("SUPPLY_DSN", "host=127.0.0.1 port=1 dbname=unavailable_test connect_timeout=2")
    failed = api.get("/admin/products")
    assert failed.status_code == 503 and failed.json() == {"detail": "database_unavailable"}
    assert failed.headers["cache-control"] == "no-store"


def test_local_and_production_configuration(browser, credentials, monkeypatch):
    monkeypatch.setenv("SUPPLY_COOKIE_SECURE", "false")
    with pytest.raises(ValueError):
        Settings.load()
    monkeypatch.setenv("SUPPLY_ENV", "local")
    monkeypatch.setenv("SUPPLY_ADMIN_ORIGINS", "http://external.invalid")
    with pytest.raises(ValueError):
        Settings.load()
    origin = "http://127.0.0.1:5173"
    monkeypatch.setenv("SUPPLY_ADMIN_ORIGINS", origin)
    monkeypatch.setenv("SUPPLY_TRUSTED_PROXIES", "127.0.0.1")
    with browser(origin=origin) as client:
        client.headers["X-Forwarded-For"] = "192.0.2.42, 192.0.2.43"
        result = signin(client, credentials)
        assert "Secure" not in result.headers["set-cookie"] and "supply-local" in client.cookies
        assert client.get("/admin/users").json()["items"][0]["last_login_ip"] == "192.0.2.43"
        assert (
            client.get("/openapi.json").json()["components"]["securitySchemes"]["AdminSession"]["name"]
            == "supply-local"
        )
    monkeypatch.delenv("SUPPLY_ADMIN_ORIGINS")
    with pytest.raises(ValueError):
        Settings.load()


def test_cli_and_maintenance(credentials, monkeypatch, capsys):
    def run(command, *args):
        monkeypatch.setattr(sys, "argv", ["cli", command, *args])
        cli.main()

    run("list-users")
    assert "owner" in capsys.readouterr().out
    with db() as conn, pytest.raises(HTTPException) as caught:
        cli.execute(conn, "create-superuser", "owner", SecretStr(credentials["password"]))
    assert caught.value.detail == "username_exists"
    monkeypatch.setattr(cli, "password", lambda: SecretStr(secrets.token_urlsafe(24)))
    run("create-superuser", "运维")
    for cmd in ("disable-user", "enable-user", "reset-password", "revoke-sessions"):
        run(cmd, "运维")
    with db() as conn:
        conn.execute("UPDATE admin_operation_log SET created_at=now()-interval '1 year'")
    run("cleanup-sessions")
    run("cleanup-logs")
    with db() as conn:
        assert not many(
            conn, "SELECT id FROM admin_operation_log WHERE created_at<now()-interval '180 days'"
        )
    assert credentials["password"] not in capsys.readouterr().out
