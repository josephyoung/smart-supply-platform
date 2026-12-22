import os
from uuid import uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg import sql

from app.agents import news_editor, pi
from app.main import app
from app.storage.db import migrate


@pytest.fixture
def approve_news(monkeypatch):
    """Editorial response for tests concerned only with discovery or storage."""

    def approve(context, report, raw):
        return pi.Report(
            {
                "decisions": [
                    {
                        "index": i,
                        "action": "include",
                        "reason": "verified",
                        "published_at": item.published_at,
                        "published_on": item.published_on,
                        "publication_note": item.publication_note,
                    }
                    for i, item in enumerate(report.items)
                ],
                "more": False,
            }
        )

    monkeypatch.setattr(news_editor, "assess", approve)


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
def api(monkeypatch, coverage, request):
    dsn = os.environ["SUPPLY_TEST_DSN"]
    schema = "case_" + uuid4().hex
    with psycopg.connect(dsn, autocommit=True) as conn:
        if not conn.info.dbname.endswith("_test"):
            pytest.fail("SUPPLY_TEST_DSN must reference an isolated _test database")
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        try:
            monkeypatch.setenv("SUPPLY_DSN", dsn)
            monkeypatch.setenv("PGOPTIONS", "-c search_path=" + schema)
            monkeypatch.setenv("SUPPLY_ADMIN_TOKEN", "owner")
            migrate()
            with TestClient(app, headers={"Authorization": "Bearer owner"}) as client:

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

                if request.config.getoption("--check-routes"):
                    client.event_hooks["response"].append(record)
                yield client
        finally:
            conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
