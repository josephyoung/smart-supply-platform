"""Cross-request authentication tests using real cookies, transactions and password checks."""

import secrets
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from time import monotonic, sleep

import pytest
from pydantic import SecretStr
from test_auth_management import create, custom, ok

from app.auth import cli
from app.storage.db import db, get, lock

COOKIE = "__Host-supply"


def test_switch_account_and_change_password_on_two_devices(api, browser, credentials):
    role = custom(api, "news_desk", ["news.read"])
    login, _ = create(api, "编辑", role["id"])
    previous = api.cookies[COOKIE]
    with browser() as second, browser() as owner, browser() as replay:
        ok(owner.post("/session", json=credentials))
        ok(second.post("/session", json=login))
        ok(api.post("/session", json=login))
        assert previous != api.cookies[COOKIE]
        replay.cookies.set(COOKIE, previous)
        assert replay.get("/admin/users").status_code == 401
        assert ok(api.get("/admin/account"))["permissions"] == ["news.read"]
        assert api.get("/admin/products").status_code == 403
        ok(api.get("/admin/news"))
        assert ok(owner.get("/admin/sessions", params={"username": "编辑"}))["total"] == 2
        new = secrets.token_urlsafe(24)
        path = "/admin/account/password"
        wrong = api.put(path, json={"current_password": new, "new_password": new})
        assert wrong.status_code == 422 and wrong.json()["detail"] == "current_password_invalid"
        ok(second.get("/session"))
        result = api.put(path, json={"current_password": login["password"], "new_password": new})
        assert result.status_code == 204 and not result.content and COOKIE not in api.cookies
        assert second.get("/session").status_code == 401
        assert ok(owner.get("/admin/sessions", params={"username": "编辑"}))["total"] == 0
        assert api.post("/session", json=login).status_code == 401
        ok(api.post("/session", json={**login, "password": new}))
        ok(owner.get("/admin/users"))
        history = ok(owner.get("/admin/logs/operations", params={"action": "account.change_password"}))
        assert [(x["result"], x["status_code"]) for x in history["items"]] == [
            ("success", 204),
            ("failed", 422),
        ]


def test_unicode_credentials_at_limits_and_account_matching(api, browser):
    username = "A" + "账" * 127
    secret = secrets.token_hex(10)
    password = " " + secret + "星" * (510 - len(secret)) + " "
    assert len(username) == 128 and len(password) == 512
    body = {"username": username, "password": password, "display_name": "中文账号"}
    result = ok(api.post("/admin/users", json=body))
    assert result["username"] == username and result["roles"] == []
    for changes in ({"password": password + "x"}, {"username": username + "x"}):
        invalid = api.post("/admin/users", json={**body, **changes})
        assert invalid.status_code == 422 and secret not in invalid.text
    with browser() as client:
        for name, pwd in [(username.lower(), password), (username, password.strip())]:
            failed = client.post("/session", json={"username": name, "password": pwd})
            assert failed.status_code == 401 and failed.json() == {"detail": "invalid_credentials"}
        ok(client.post("/session", json={"username": " " + username + " ", "password": password}))
        assert ok(client.get("/session"))["username"] == username
        assert ok(client.get("/admin/account"))["permissions"] == []
        assert client.get("/admin/users").status_code == 403


@pytest.mark.parametrize("action", ["reset-password", "disable-user"])
def test_inflight_login_cannot_restore_old_access(api, browser, action):
    """Hold the user row until login has verified the real password and reached its final UPDATE."""
    login, user = create(api, "changing")
    new = SecretStr(secrets.token_urlsafe(26))
    with browser() as client, ThreadPoolExecutor(max_workers=1) as pool:
        with db() as conn:
            lock(conn, "admin:rbac")
            get(conn, "SELECT id FROM admin_user WHERE id=%s FOR UPDATE", (user["id"],))
            attempt = pool.submit(client.post, "/session", json=login)
            deadline = monotonic() + 10
            # Observe only a waiter blocked by this transaction. Never depend on hash timing.
            with db() as monitor:
                monitor.autocommit = True
                while not monitor.execute(
                    """SELECT EXISTS(SELECT FROM pg_stat_activity
                    WHERE datname=current_database() AND %s=ANY(pg_blocking_pids(pid)))""",
                    (conn.info.backend_pid,),
                ).fetchone()["exists"]:
                    assert not attempt.done() and monotonic() < deadline
                    sleep(0.02)
            cli.execute(conn, action, login["username"], new if action == "reset-password" else None)
        res = attempt.result(timeout=10)
        assert res.status_code == 401 and "set-cookie" not in res.headers
        assert ok(api.get("/admin/sessions", params={"username": login["username"]}))["total"] == 0
        assert ok(api.get(f"/admin/users/{user['id']}"))["last_login_at"] is None
        if action == "reset-password":
            ok(client.post("/session", json={**login, "password": new.get_secret_value()}))


def test_concurrent_role_changes_publish_one_version_and_one_audit(api, browser, credentials):
    role = custom(api, "reviewers", ["news.read"])
    login, _ = create(api, "reviewer", role["id"])
    target = f"/admin/roles/{role['id']}/permissions"
    with browser() as second, browser() as reviewer:
        ok(second.post("/session", json=credentials))
        ok(reviewer.post("/session", json=login))
        assert ok(reviewer.get("/admin/account"))["permissions"] == ["news.read"]
        gate = Barrier(2, timeout=10)

        def replace(client, code):
            gate.wait()
            return client.put(target, json={"permissions": [code], "expected_version": role["version"]})

        with ThreadPoolExecutor(max_workers=2) as pool:
            one = pool.submit(replace, api, "products.read")
            two = pool.submit(replace, second, "company.read")
            saved, stale = sorted([one.result(15), two.result(15)], key=lambda x: x.status_code)
        assert saved.status_code == 200 and saved.json()["version"] == role["version"] + 1
        assert stale.status_code == 409 and stale.json()["detail"] == "stale_version"
        assert ok(reviewer.get("/admin/account"))["permissions"] == saved.json()["permissions"]
        assert reviewer.get("/admin/news").status_code == 403
        audit = ok(api.get("/admin/logs/operations", params={"action": "roles.assign_permissions"}))
        assert {item["request_id"]: item["result"] for item in audit["items"]} == {
            saved.headers["x-request-id"]: "success",
            stale.headers["x-request-id"]: "failed",
        }


def test_each_import_permission_is_checked_before_commit(api, browser):
    base = "/admin/quote-imports"
    body = {"content": "型号,今日底价,国内仓库存,海外仓库存\nH100 SXM,108.51,6,3"}
    role = custom(api, "importer", ["products.import"])
    login, _ = create(api, "import-user", role["id"])
    target = f"/admin/roles/{role['id']}/permissions"

    def grant(codes):
        nonlocal role
        role = ok(api.put(target, json={"expected_version": role["version"], "permissions": codes}))

    with browser() as client:
        ok(client.post("/session", json=login))
        assert client.post(base + "/preview", json=body).status_code == 403
        grant(["products.read", "products.import"])
        preview = ok(client.post(base + "/preview", json=body))
        assert preview["can_apply"]
        apply = f"{base}/{preview['id']}/apply"
        before = ok(api.get("/admin/products/h100"))
        required = ["products.import", "products.write", "products.price"]
        for missing in required:
            grant([key for key in required if key != missing])
            assert client.post(apply).status_code == 403
            assert ok(api.get("/admin/products/h100")) == before
        grant(required)
        result = ok(client.post(apply))
        assert result["count"] == 1 and result["applied"]
        after = ok(api.get("/admin/products/h100"))
        assert after["owner_floor_cny"] == "108.51" and after["domestic"] == 6
        assert ok(client.post(apply)) == result
        assert ok(api.get("/admin/products/h100")) == after
        public = ok(client.get("/v1/products/h100"))
        assert "owner_floor_cny" not in public and public["domestic"] == 6


def test_session_cleanup_preserves_active_sessions_and_retained_logs(api, browser, credentials):
    with browser() as other:
        ok(other.post("/session", json=credentials))
        ok(other.delete("/session"))
        assert ok(api.get("/admin/sessions"))["total"] == 1
        with db() as conn:
            conn.execute(
                "UPDATE admin_login_log SET created_at=now()-interval '10 years' WHERE event='logout'"
            )
            cli.execute(conn, "cleanup-sessions")
            cli.execute(conn, "cleanup-logs")
            assert get(conn, "SELECT count(*) AS n FROM admin_session")["n"] == 1
        assert ok(api.get("/session"))["username"] == "owner"
        assert ok(api.get("/admin/logs/login?event=logout"))["total"] == 0
        assert ok(api.get("/admin/logs/login?event=login&success=true"))["total"] == 2
        for cmd in ("cleanup-logs", "cleanup-sessions"):
            events = ok(api.get("/admin/logs/operations", params={"action": "cli." + cmd}))
            assert events["total"] == 1 and events["items"][0]["username"] == "[CLI]"
