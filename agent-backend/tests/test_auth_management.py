import secrets
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

from app.storage.db import db, get


def ok(response):
    assert response.is_success, response.text
    return response.json() if response.content else None


def roles(client):
    return {r["code"]: r["id"] for r in ok(client.get("/admin/roles"))["items"]}


def create(client, name, *role_ids, enabled=True):
    login = {"username": name, "password": secrets.token_urlsafe(20)}
    data = ok(
        client.post(
            "/admin/users",
            json={**login, "display_name": "账号 " + name, "role_ids": role_ids, "enabled": enabled},
        )
    )
    assert "password" not in data and "password_hash" not in data
    return login, data


def custom(client, code, permissions):
    return ok(
        client.post(
            "/admin/roles", json={"code": code, "name": "角色 " + code, "permissions": permissions}
        )
    )


def test_admin_users_and_devices(api, browser):
    role = roles(api)["operator"]
    login, user = create(api, "运营1", role)
    url = f"/admin/users/{user['id']}"
    version = {"expected_version": user["version"]}
    assert (
        api.post("/admin/users", json={**login, "display_name": "其他"}).json()["detail"]
        == "username_exists"
    )
    assert (
        api.post(
            "/admin/users",
            json={**login, "username": "orphan", "display_name": "other", "role_ids": [999999]},
        ).status_code
        == 422
    )
    assert ok(api.get("/admin/users", params={"q": "orphan"}))["total"] == 0
    assert ok(api.get(url)) == user
    assert ok(
        api.get(
            "/admin/users",
            params={
                "username": "运营",
                "role_id": role,
                "enabled": True,
                "display_name": "账号",
                "limit": 1,
            },
        )
    )["items"] == [user]
    assert ok(api.get("/admin/users", params={"q": "运营", "offset": 1})) == {"items": [], "total": 1}
    changed = ok(api.patch(url, json={**version, "display_name": "新名称"}))
    assert changed["version"] == 2
    assert api.patch(url, json={**version, "enabled": False}).json()["detail"] == "stale_version"
    with browser() as a, browser() as b:
        ok(a.post("/session", json=login))
        ok(b.post("/session", json=login))
        assert ok(api.get(url))["active_sessions"] == 2
        devices = ok(api.get("/admin/sessions", params={"username": "运营"}))
        assert devices["total"] == 2 and not any(s["current"] for s in devices["items"])
        assert all("token_digest" not in s for s in devices["items"])
        assert sum(s["current"] for s in ok(api.get("/admin/sessions"))["items"]) == 1
        ok(api.delete("/admin/sessions/" + devices["items"][0]["id"]))
        assert sorted(c.get("/session").status_code for c in (a, b)) == [200, 401]
        ok(api.delete(url + "/sessions"))
        assert all(c.get("/session").status_code == 401 for c in (a, b))
        ok(a.post("/session", json=login))
        disabled = ok(api.patch(url, json={"expected_version": 2, "enabled": False}))
        assert not disabled["enabled"] and disabled["active_sessions"] == 0
        assert a.get("/session").status_code == 401
        assert a.post("/session", json=login).json() == {"detail": "invalid_credentials"}
        ok(api.patch(url, json={"expected_version": 3, "enabled": True}))
        assert a.get("/session").status_code == 401
        ok(a.post("/session", json=login))
        new = secrets.token_urlsafe(32)
        ok(api.put(url + "/password", json={"expected_version": 4, "new_password": new}))
        assert a.get("/session").status_code == 401
        assert a.post("/session", json=login).status_code == 401
        ok(a.post("/session", json={**login, "password": new}))
        assert ok(api.get(url))["version"] == 5


def test_role_changes_apply_immediately(api, browser):
    all_roles = roles(api)
    assert set(all_roles) == {"super_admin", "operator", "viewer"}
    catalog = ok(api.get("/admin/permissions"))["items"]
    codes = {p["code"] for m in catalog for p in m["items"]}
    assert codes == set(ok(api.get("/admin/account"))["permissions"])
    assert set(custom(api, "all_permissions", sorted(codes))["permissions"]) == codes
    extra = custom(api, "media-team", ["media.upload"])
    url = f"/admin/roles/{extra['id']}"
    assert ok(api.get(url))["user_count"] == 0
    assert api.post("/admin/roles", json={"code": extra["code"], "name": "again"}).status_code == 409
    assert (
        api.post(
            "/admin/roles", json={"code": "bad", "name": "invalid", "permissions": ["made.up"]}
        ).status_code
        == 422
    )
    assert ok(api.get("/admin/roles", params={"q": "invalid"}))["total"] == 0
    login, user = create(api, "helper", extra["id"], all_roles["viewer"])
    with browser() as helper:
        ok(helper.post("/session", json=login))
        me = ok(helper.get("/admin/account"))
        assert {"media.upload", "products.read"} <= set(me["permissions"])
        assert helper.get("/admin/users").status_code == 403
        disabled = ok(api.patch(url, json={"enabled": False, "expected_version": 1}))
        assert disabled["user_count"] == 1
        assert "media.upload" not in ok(helper.get("/admin/account"))["permissions"]
        assert api.patch(url, json={"enabled": True, "expected_version": 1}).status_code == 409
        ok(api.patch(url, json={"enabled": True, "description": "更新", "expected_version": 2}))
        assert "media.upload" in ok(helper.get("/admin/account"))["permissions"]
        assigned = ok(
            api.put(url + "/permissions", json={"permissions": ["fx.write"], "expected_version": 3})
        )
        assert assigned["version"] == 4
        assert "fx.write" in ok(helper.get("/admin/account"))["permissions"]
        assert "media.upload" not in ok(helper.get("/admin/account"))["permissions"]
        assert api.delete(url + "?expected_version=4").json()["detail"] == "role_in_use"
        ok(api.put(f"/admin/users/{user['id']}/roles", json={"role_ids": [], "expected_version": 1}))
        assert ok(helper.get("/admin/account"))["permissions"] == []
        assert helper.get("/admin/products").status_code == 403
        assert ok(helper.get("/session"))["username"] == "helper"
        ok(api.delete(url + "?expected_version=4"))
        assert api.get(url).status_code == 404
        assert api.delete(f"/admin/roles/{all_roles['viewer']}?expected_version=1").status_code == 409


def test_admin_role_protection_and_delegated_users(api, browser):
    role_ids = roles(api)
    owner = ok(api.get("/admin/account"))
    owner_url = "/admin/users/" + str(owner["id"])
    super_url = "/admin/roles/" + str(role_ids["super_admin"])
    assert (
        api.patch(owner_url, json={"enabled": False, "expected_version": 1}).json()["detail"]
        == "last_super_admin"
    )
    assert (
        api.put(owner_url + "/roles", json={"expected_version": 1, "role_ids": []}).json()["detail"]
        == "last_super_admin"
    )
    assert ok(api.get(owner_url))["version"] == 1
    assert api.patch(super_url, json={"expected_version": 1, "enabled": False}).status_code == 409
    assert (
        api.put(super_url + "/permissions", json={"expected_version": 1, "permissions": []}).status_code
        == 409
    )
    allowed = [
        "users.create",
        "users.update",
        "users.reset_password",
        "users.assign_roles",
        "users.revoke_sessions",
        "roles.write",
        "roles.assign_permissions",
        "sessions.revoke",
        "products.read",
    ]
    custom_role = custom(api, "delegated", allowed)
    login, user = create(api, "assistant", custom_role["id"])
    inactive = custom(api, "inactive", ["audit.operation.read"])
    ok(api.patch("/admin/roles/" + str(inactive["id"]), json={"expected_version": 1, "enabled": False}))
    device = ok(api.get("/admin/sessions"))["items"][0]
    with browser() as operator:
        ok(operator.post("/session", json=login))
        assert (
            operator.patch(owner_url, json={"expected_version": 1, "enabled": False}).status_code == 403
        )
        assert (
            operator.put(
                owner_url + "/password",
                json={"expected_version": 1, "new_password": secrets.token_urlsafe(20)},
            ).status_code
            == 403
        )
        assert operator.delete(owner_url + "/sessions").status_code == 403
        assert operator.delete("/admin/sessions/" + device["id"]).status_code == 403
        assert (
            operator.put(
                f"/admin/users/{user['id']}/roles",
                json={"expected_version": 1, "role_ids": [role_ids["super_admin"]]},
            ).status_code
            == 403
        )
        assert (
            operator.put(
                f"/admin/roles/{custom_role['id']}/permissions",
                json={"expected_version": 1, "permissions": ["users.read"]},
            ).status_code
            == 403
        )
        for forbidden in (role_ids["super_admin"], role_ids["operator"], inactive["id"]):
            assert (
                operator.post(
                    "/admin/users",
                    json={
                        "username": "upgrade",
                        "display_name": "upgrade",
                        "password": secrets.token_urlsafe(18),
                        "role_ids": [forbidden],
                    },
                ).status_code
                == 403
            )
        assert (
            operator.post(
                "/admin/roles", json={"code": "new", "name": "new", "permissions": ["audit.login.read"]}
            ).status_code
            == 403
        )
        assert (
            operator.patch(
                f"/admin/roles/{inactive['id']}", json={"expected_version": 2, "enabled": True}
            ).status_code
            == 403
        )
        lesser = custom(operator, "limited", ["products.read"])
        create(operator, "subordinate", lesser["id"])
        assert ok(api.get("/admin/users", params={"username": "upgrade"}))["total"] == 0


def test_concurrent_last_superuser(api, browser):
    login, user = create(api, "backup", roles(api)["super_admin"])
    first = ok(api.get("/admin/account"))["id"]
    with browser() as other:
        ok(other.post("/session", json=login))

        def disable(client, ident):
            return client.patch(
                f"/admin/users/{ident}", json={"expected_version": 1, "enabled": False}
            ).status_code

        with ThreadPoolExecutor(max_workers=2) as pool:
            calls = [pool.submit(disable, api, first), pool.submit(disable, other, user["id"])]
            assert sorted(f.result(timeout=15) for f in calls) == [200, 409]
        with db() as conn:
            assert get(conn, "SELECT count(*) AS n FROM admin_user WHERE enabled")["n"] == 1


def test_operation_audit_transaction_and_filters(api, browser):
    url = "/admin/products"
    created = api.post(url, json={"sku": "audit_product", "name": "audit", "series": "example"})
    ok(created)
    assert (
        api.post(url, json={"sku": "audit_product", "name": "audit", "series": "example"}).status_code
        == 409
    )
    with browser() as anon:
        assert anon.get(url).status_code == 401
    start = datetime.now(UTC) - timedelta(minutes=10)
    params = {
        "username": "own",
        "module": "products",
        "action": "products.create",
        "start": start.isoformat(),
        "limit": 1,
    }
    audit = ok(api.get("/admin/logs/operations", params=params))
    assert audit["total"] == 2 and audit["items"][0]["result"] == "failed"
    success = ok(api.get("/admin/logs/operations", params={**params, "result": "success"}))["items"][0]
    assert (
        success["request_id"] == created.headers["x-request-id"]
        and success["resource_id"] == "audit_product"
    )
    assert ok(api.get(f"/admin/logs/operations/{success['id']}")) == success
    denied = ok(api.get("/admin/logs/operations?result=denied"))
    assert denied["items"][0]["status_code"] == 401 and denied["items"][0]["user_id"] is None
    assert api.get("/admin/logs/login?start=2020-01-01").status_code == 422
    assert (
        api.get(
            "/admin/logs/login", params={"start": start.isoformat(), "end": start.isoformat()}
        ).status_code
        == 422
    )
    assert ok(api.get("/admin/logs/login?event=login&success=true&username=own"))["total"] == 1
    # Deliberately reject a successful audit insert inside this disposable schema.
    with db() as conn:
        conn.execute("""ALTER TABLE admin_operation_log ADD CHECK
            (action<>'products.create' OR result<>'success' OR resource_id<>'rollback')""")
    assert (
        api.post(url, json={"sku": "rollback", "name": "rejected", "series": "example"}).status_code
        == 409
    )
    assert api.get(url + "/rollback").status_code == 404
    assert ok(api.get("/admin/logs/operations", params={**params, "result": "success"}))["total"] == 1
