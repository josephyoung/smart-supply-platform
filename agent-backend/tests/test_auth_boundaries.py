import json
import re
from uuid import uuid4

from test_auth_management import create, custom, ok, roles

from app.auth.permissions import POLICIES
from app.main import app
from app.storage.db import ROOT, db, get, many, migrate


def test_migration_from_previous_release(database):
    migrations = sorted((ROOT / "migrations").glob("*.sql"))
    with db() as conn:
        conn.execute("CREATE TABLE migration(name text PRIMARY KEY, applied timestamptz DEFAULT now())")
        for path in migrations:
            if path.name.startswith("019_"):
                break
            conn.execute(path.read_text(encoding="utf8"))
            conn.execute("INSERT INTO migration(name) VALUES (%s)", (path.name,))
        conn.execute("UPDATE product SET domestic=901 WHERE sku='h100'")
        products = many(conn, "SELECT * FROM product ORDER BY sku")
        sources = many(conn, "SELECT * FROM news_source ORDER BY id")
        regions = many(conn, "SELECT * FROM market_rule ORDER BY region")
    migrate()
    migrate()
    with db() as conn:
        assert products == many(conn, "SELECT * FROM product ORDER BY sku")
        assert sources == many(conn, "SELECT * FROM news_source ORDER BY id")
        assert regions == many(conn, "SELECT * FROM market_rule ORDER BY region")
        assert not many(conn, "SELECT id FROM admin_user")
        assert get(conn, "SELECT count(*) AS n FROM migration")["n"] == len(migrations)
        assert get(conn, "SELECT count(*) AS n FROM admin_role")["n"] == 3
        assert get(conn, "SELECT count(*) AS n FROM admin_permission")["n"] == 39


def test_contract_and_rbac_coverage(api, browser):
    spec = ok(api.get("/openapi.json"))
    assert spec == app.openapi() == json.loads((ROOT / "openapi.json").read_text(encoding="utf8"))
    assert set(spec["components"]["securitySchemes"]) == {"AdminSession"}
    assert not spec["paths"]["/session"]["post"].get("security")
    assert not spec["paths"]["/session"]["delete"].get("security")
    assert spec["paths"]["/session"]["get"]["security"] == [{"AdminSession": []}]
    grants = set(ok(api.get("/admin/account"))["permissions"])
    used = set()
    login, _ = create(api, "unassigned")
    seen = set()
    with browser() as anon, browser() as none:
        ok(none.post("/session", json=login))
        for path, methods in spec["paths"].items():
            for method, details in methods.items():
                if not path.startswith("/admin/"):
                    if path != "/session":
                        assert not details.get("security")
                    continue
                key = method.upper() + " " + path.removeprefix("/admin")
                policy = POLICIES[key]
                seen.add(key)
                assert details["security"] == [{"AdminSession": []}]
                assert details["x-permissions"] == list(policy.requires)
                assert details["x-conditional-permissions"] == policy.conditional
                used.update(policy.requires)
                # Use the declared methods without a body: access must precede validation and writes.
                url = re.sub(r"\{[^}]+\}", "1", path)
                result = anon.request(method, url)
                assert result.status_code == 401 and result.headers["cache-control"] == "no-store", key
                if policy.requires:
                    denied = none.request(method, url)
                    assert denied.status_code == 403 and denied.json()["detail"] == "forbidden", key
                else:
                    assert key in {"GET /account", "PUT /account/password"}
        assert ok(none.get("/admin/account"))["permissions"] == []
        assert none.put("/admin/account/password", json={}).status_code == 422
        assert anon.get("/v1/products").is_success
        assert anon.get("/v1/news").is_success
        assert anon.get("/v1/company").is_success
        assert anon.get("/health/ready").is_success
        assert anon.get("/assets/news-default.webp").is_success
    assert used == grants and seen == set(POLICIES)


def test_viewer_and_operator(api, browser):
    role = roles(api)
    with browser() as viewer, browser() as op:
        for client, code in [(viewer, "viewer"), (op, "operator")]:
            login, _ = create(api, "u_" + code, role[code])
            ok(client.post("/session", json=login))
            for path in ("products", "news", "company", "media", "runs", "fx-schedule", "market-rules"):
                ok(client.get("/admin/" + path))
            for path in (
                "users",
                "roles",
                "logs/login",
                "sessions",
                "agent-prompts",
                "collection-settings",
                "agent-usage",
            ):
                assert client.get("/admin/" + path).status_code == 403
        for key in POLICIES:
            method, path = key.split()
            if method != "GET" and path not in ("/account/password", "/markdown/preview"):
                assert (
                    viewer.request(method, "/admin" + re.sub(r"\{[^}]+\}", "1", path)).status_code
                    == 403
                ), key
        ok(
            op.post(
                "/admin/products",
                json={"sku": "managed", "series": "local", "name": "Managed", "owner_floor_cny": "100"},
            )
        )
        assert (
            op.post(
                "/admin/news-runs", json={"preview": True, "prompt_override": "override"}
            ).status_code
            == 403
        )
        assert (
            op.patch(
                "/admin/collection-settings", json={"expected_version": 1, "token_budget": 200}
            ).status_code
            == 403
        )
        assert op.post("/admin/fx-runs", json={"preview": True}).status_code == 202
        prompt = uuid4().hex
        job = ok(api.post("/admin/fx-runs", json={"preview": True, "prompt_override": prompt}))
        with db() as conn:
            conn.execute(
                """UPDATE run SET result='{"usage":{"calls":1},"prior_attempt":{"usage":{"calls":2}}}'::jsonb
                   WHERE id=%s""",
                (job["job_id"],),
            )
        path = f"/admin/runs/{job['job_id']}"
        for c in (op, viewer):
            for row in [ok(c.get(path)), *ok(c.get("/admin/runs"))["items"]]:
                assert row["prompt_override"] is None and "usage" not in str(row["result"])
        original = ok(api.get(path))
        assert original["prompt_override"] == prompt
        assert original["result"]["prior_attempt"]["usage"] == {"calls": 2}


def test_field_level_permissions(api, browser):
    perms = [
        "products.write",
        "news.write",
        "news.sources",
        "market.rules",
        "collection.run",
        "users.create",
        "roles.write",
        "collection.retry",
    ]
    role = custom(api, "limited", perms)
    login, _ = create(api, "limited", role["id"])
    with browser() as client:
        ok(client.post("/session", json=login))

        def forbidden(method, path, body):
            response = client.request(method, "/admin/" + path, json=body)
            assert response.status_code == 403, (path, response.text)

        product = {"name": "Local product", "sku": "local", "series": "test"}
        forbidden("POST", "products", {**product, "platform_price_cny": 123})
        ok(client.post("/admin/products", json=product))
        for method, path in [("PATCH", "products/local"), ("PUT", "products/local/daily-quote")]:
            forbidden(method, path, {"expected_version": 1, "owner_floor_cny": "100"})
        assert ok(api.get("/admin/products/local"))["owner_floor_cny"] is None
        ok(client.patch("/admin/products/local", json={"expected_version": 1, "domestic": 9}))
        story = {
            "source_id": "manual",
            "source_name": "sample",
            "external_id": "check",
            "title": "example",
            "visible": True,
            "markdown": "## 摘要\n\n示例\n\n## 正文\n\n新闻原文\n\n![图](/assets/rack.webp)",
        }
        forbidden("POST", "news", story)
        article = ok(api.post("/admin/news", json=story))
        forbidden(
            "PATCH",
            "news/" + str(article["id"]),
            {"expected_version": article["version"], "title": "replacement"},
        )
        forbidden("PUT", f"news/{article['id']}/visibility", {"expected_version": 1, "visible": True})
        forbidden("PATCH", "news-sources/source", {"enabled": True, "expected_version": 1})
        forbidden(
            "PATCH",
            "market-rules",
            {"changes": {"EUROPE": {"expected_version": 1, "interval_minutes": 60}}},
        )
        forbidden(
            "POST",
            "users",
            {"username": "new", "password": uuid4().hex, "display_name": "new", "role_ids": [1]},
        )
        forbidden("POST", "roles", {"code": "new", "name": "new", "permissions": ["products.write"]})
        for path in ("news-runs", "fx-runs", "market-runs"):
            forbidden("POST", path, {"preview": True, "prompt_override": "external"})
        job = ok(api.post("/admin/fx-runs", json={"preview": True, "prompt_override": "external"}))
        forbidden("POST", f"runs/{job['job_id']}/retry", {})
        with db() as conn:
            assert get(conn, "SELECT count(*) AS n FROM run")["n"] == 1
