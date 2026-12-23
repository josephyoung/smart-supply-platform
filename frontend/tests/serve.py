"""Playwright 本地同源站点。每次运行在专用测试库中新建临时 schema。"""

import os
import secrets
import signal
import sys
import threading
import time
from pathlib import Path
from uuid import uuid4

import psycopg
import uvicorn
from psycopg import sql
from starlette.staticfiles import StaticFiles

FRONT = Path(__file__).resolve().parents[1]
BACK = FRONT.parent / "agent-backend"
sys.path.insert(0, str(BACK))


def controlled_investigation(job, context, rule):
    """仅替换外部模型和网络。任务状态、去重、报价及文章写入都经过真实 worker。"""
    from app.agents.pi import Report, ResearchError

    time.sleep(0.35)
    if job["kind"] == "fx":
        return (
            {
                "status": "quoted",
                "rate": "7.1234",
                "cross_rates": {},
                "url": "https://example.org/fx",
                "source_day": "2026-12-16",
                "published_at": "2026-12-16T00:00:00Z",
            },
            Report({}),
            [],
            {},
        )
    if "验收超时" in rule["instruction"]:
        raise ResearchError("agent_timeout")
    if job["kind"] == "market":
        if "验收无价" in rule["instruction"]:
            return {"status": "missing", "reason": "no_price"}, Report({}), [], {}
        return (
            {
                "status": "quoted",
                "quote": {
                    "merchant": "测试商户",
                    "url": "https://example.org/quote",
                    "source_quoted_at": "2026-12-15",
                    "amount": "12100.00" if job["target"] == "TEST5" else "22100.00",
                    "amount_max": "23100.00" if job["target"] == "TEST5" else None,
                    "currency": "USD",
                },
            },
            Report({}),
            [],
            {},
        )
    story = {
        "source_name": "联调来源",
        "title": "独立测试库算力资讯",
        "summary": "测试摘要",
        "body": "本地模拟采集报告中的正文。",
        "url": "https://example.org/supply/" + job["target"],
        "published_at": "2026-12-16T20:10:22Z",
        "category_id": context["categories"][0]["id"]
        if context["categories"]
        else None,
        "tags": ["GPU", "服务器"],
        "theme": "rack.webp",
        "alt": "机房",
        "publish": True,
    }
    if "仅日期" in rule["instruction"]:
        story["published_at"] = None
        story["published_on"] = "2026-12-16"
    files = [
        (BACK / "assets" / f).read_bytes()
        for f in ("vera.webp", "body-vera.webp", "rack.webp")
    ]
    return {"items": [story]}, Report({}), [files], {}


def serve():
    from app.jobs import worker
    from app.main import app
    from app.storage.db import migrate

    migrate()
    token = secrets.token_urlsafe(32)
    os.environ["SUPPLY_ADMIN_TOKEN"] = token
    port = int(os.environ.get("SUPPLY_E2E_PORT", "18920"))
    host = f"127.0.0.1:{port}"
    if (FRONT / "admin/dist").exists():
        app.mount("/console", StaticFiles(directory=FRONT / "admin/dist", html=True))
    app.mount("/", StaticFiles(directory=FRONT / "customer/dist/h5", html=True))

    async def gateway(scope, receive, send):
        # 业务回归使用已登录的测试网关。登录契约独立由 login.mjs 和 gateway.py 覆盖。
        if scope["type"] == "http" and scope["path"] == "/session":
            from starlette.responses import JSONResponse, Response

            if scope["method"] == "GET":
                return await JSONResponse({"username": "test"})(scope, receive, send)
            return await Response(status_code=204)(scope, receive, send)
        if scope["type"] == "http" and scope["path"].startswith("/admin/"):
            headers = {k: v for k, v in scope["headers"] if k != b"authorization"}
            if (
                headers.get(b"host") == host.encode()
                and headers.get(b"origin", b"http://" + host.encode())
                == b"http://" + host.encode()
                and headers.get(b"x-requested-with") == b"SupplyConsole"
            ):
                headers[b"authorization"] = b"Bearer " + token.encode()
            scope = {**scope, "headers": list(headers.items())}
        await app(scope, receive, send)

    worker.investigate = controlled_investigation
    stop = threading.Event()
    server = uvicorn.Server(
        uvicorn.Config(gateway, host="127.0.0.1", port=port, log_level="warning")
    )

    def lifetime():
        while not server.started:
            if stop.wait(0.02):
                return
        try:
            print("ready", flush=True)
            os.read(0, 1)
        finally:
            # Playwright 正常收尾或父进程意外退出都会关闭管道。
            server.should_exit = True

    def consume():
        while not stop.wait(0.12):
            if worker.once():
                from app.storage.db import db

                with db() as conn:
                    conn.execute(
                        "UPDATE observation SET expires=now() WHERE region='TEST5' AND expires>now()"
                    )

    thread = threading.Thread(target=consume, daemon=True)
    thread.start()
    threading.Thread(target=lifetime, daemon=True).start()
    try:
        server.run()
    finally:
        stop.set()
        thread.join()


if __name__ == "__main__":
    # Uvicorn 收尾时会重发捕获到的信号。让 SIGTERM 也执行外层 finally。
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    dsn = os.environ["SUPPLY_TEST_DSN"]
    schema = "frontend_" + uuid4().hex
    with psycopg.connect(dsn, autocommit=True) as conn:
        if not conn.info.dbname.endswith("_test"):
            raise SystemExit("SUPPLY_TEST_DSN 必须指向以 _test 结尾的独立数据库")
        schema_id = sql.Identifier(schema)
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(schema_id))
        try:
            # 显式设置连接参数，不允许外部 PGOPTIONS 改变 worker 数据范围。
            os.environ["SUPPLY_DSN"] = psycopg.conninfo.make_conninfo(
                dsn, options="-csearch_path=" + schema
            )
            serve()
        finally:
            conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(schema_id))
