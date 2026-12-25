import os
import secrets
from uuid import uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg import sql
from pydantic import SecretStr

from app.auth.cli import execute
from app.main import app
from app.storage.db import db, migrate

ORIGIN = "https://console.example.test"


def pytest_addoption(parser):
    parser.addoption(
        "--check-routes",
        action="store_true",
        help="Require a successful call to each OpenAPI operation",
    )


@pytest.fixture(scope="session")
def coverage(request):
    seen = set()
    yield seen
    if request.config.getoption("--check-routes"):
        expected = {
            (method.upper(), path)
            for path, methods in app.openapi()["paths"].items()
            for method in methods
        }
        missing = expected - seen
        reporter = request.config.pluginmanager.get_plugin("terminalreporter")
        if reporter:
            reporter.write_line(f"HTTP 2xx: {len(expected & seen)}/{len(expected)} OpenAPI operations")
        assert not missing, sorted(missing)


@pytest.fixture
def database(monkeypatch):
    dsn = os.environ["SUPPLY_TEST_DSN"]
    schema = "case_" + uuid4().hex
    with psycopg.connect(dsn, autocommit=True) as conn:
        if not conn.info.dbname.endswith("_test"):
            pytest.fail("SUPPLY_TEST_DSN must reference an isolated _test database")
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        try:
            monkeypatch.setenv("SUPPLY_DSN", dsn)
            monkeypatch.setenv("PGOPTIONS", "-c search_path=" + schema)
            monkeypatch.setenv("SUPPLY_ENV", "test")
            monkeypatch.setenv("SUPPLY_ADMIN_ORIGINS", ORIGIN)
            for key in (
                "COOKIE_NAME",
                "COOKIE_SECURE",
                "COOKIE_SAMESITE",
                "TRUSTED_PROXIES",
                "SESSION_SECONDS",
                "LOGIN_WINDOW_SECONDS",
                "LOGIN_IP_LIMIT",
                "LOGIN_ACCOUNT_LIMIT",
            ):
                monkeypatch.delenv("SUPPLY_" + key, raising=False)
            yield schema
        finally:
            conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


@pytest.fixture
def credentials(database):
    migrate()
    password = secrets.token_urlsafe(20)
    with db() as conn:
        execute(conn, "create-superuser", "owner", SecretStr(password))
    return {"username": "owner", "password": password}


@pytest.fixture
def browser(coverage, request, credentials):
    def record(response):
        if response.is_success:
            from starlette.routing import compile_path

            method = response.request.method
            for path, methods in app.openapi()["paths"].items():
                if method.lower() in methods and compile_path(path)[0].fullmatch(
                    response.request.url.path
                ):
                    coverage.add((method, path))
                    break

    def new_client(origin=ORIGIN, ip="127.0.0.1"):
        client = TestClient(
            app,
            base_url=origin,
            client=(ip, 50000),
            headers={"X-Requested-With": "SupplyConsole", "Origin": origin},
        )
        if request.config.getoption("--check-routes"):
            client.event_hooks["response"].append(record)
        return client

    return new_client


@pytest.fixture
def api(browser, credentials):
    with browser() as client:
        response = client.post("/session", json=credentials)
        assert response.status_code == 204, response.text
        yield client
