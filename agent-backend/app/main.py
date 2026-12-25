import mimetypes

from fastapi import FastAPI, HTTPException
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from psycopg import IntegrityError, OperationalError
from psycopg.errors import UndefinedTable
from pydantic import ValidationError

from app import contracts as res
from app.api import administrators, audit, content, news, pricing, products, session, tasks
from app.auth.dependencies import console_headers, lifespan
from app.domain import news_card
from app.storage.db import DB, ROOT, one


class SupplyAPI(FastAPI):
    def openapi(self):
        if self.openapi_schema:
            return self.openapi_schema
        schema = super().openapi()
        if hasattr(self.state, "auth"):
            schema["components"]["securitySchemes"]["AdminSession"]["name"] = (
                self.state.auth.cookie_name
            )
        for path, methods in schema["paths"].items():
            if path == "/session" or path.startswith("/admin/"):
                for operation in methods.values():
                    operation.setdefault("parameters", []).append(
                        {
                            "name": "X-Requested-With",
                            "in": "header",
                            "required": True,
                            "schema": {"type": "string", "const": "SupplyConsole"},
                            "description": "同源管理请求，写操作还需由浏览器发送可信 Origin。",
                        }
                    )
        return schema


app = SupplyAPI(title="智能供应链平台后端", version="1.0.0", lifespan=lifespan)
app.middleware("http")(console_headers)
app.include_router(session.router, tags=["登录会话"])
for module in (products, pricing, content, news, tasks, session, administrators, audit):
    if hasattr(module, "public"):
        app.include_router(module.public, tags=["客户"])
    app.include_router(module.admin, prefix="/admin", tags=["货主"])

mimetypes.add_type("image/webp", ".webp")
app.mount("/assets", StaticFiles(directory=ROOT / "assets"), name="assets")


@app.exception_handler(IntegrityError)
async def conflict(request, exc):
    if exc.diag.constraint_name in ("admin_role_name_key", "admin_role_code_key"):
        return JSONResponse({"detail": "role_exists"}, 409)
    if (exc.diag.table_name or "").startswith("admin_"):
        return JSONResponse({"detail": "conflict"}, 409)
    return JSONResponse({"detail": "conflict", "constraint": exc.diag.constraint_name}, 409)


@app.exception_handler(RequestValidationError)
async def bad_request(request, exc):
    if request.scope["path"].startswith(
        ("/session", "/admin/account", "/admin/users", "/admin/roles", "/admin/sessions", "/admin/logs")
    ):
        return JSONResponse({"detail": "invalid_request"}, 422)
    if request.scope["path"].startswith("/admin/"):
        # Keep the business form field locations without echoing rejected input or an upload.
        errors = [{k: e[k] for k in ("loc", "type", "msg")} for e in exc.errors()]
        return JSONResponse({"detail": errors}, 422)
    return await request_validation_exception_handler(request, exc)


@app.exception_handler(ValidationError)
async def validation(request, exc):
    return JSONResponse(
        {"detail": exc.errors(include_input=False, include_context=False, include_url=False)}, 422
    )


@app.exception_handler(OperationalError)
async def unavailable(request, exc):
    return JSONResponse({"detail": "database_unavailable"}, 503)


@app.exception_handler(UndefinedTable)
async def schema_unavailable(request, exc):
    # Remain closed while the application and migration versions are out of sync.
    return JSONResponse({"detail": "service_unavailable"}, 503)


@app.get("/health/live", response_model=dict[str, str])
def live():
    return {"status": "ok"}


@app.get("/health/ready", response_model=dict[str, str])
def ready(conn: DB):
    if not one(conn, "SELECT to_regclass('migration') AS present")["present"]:
        raise HTTPException(503, "migrate_first")
    migrations = sorted(p.name for p in (ROOT / "migrations").glob("*.sql"))
    if not all(one(conn, "SELECT 1 FROM migration WHERE name=%s", (v,)) for v in migrations):
        raise HTTPException(503, "migrate_first")
    if not (ROOT / news_card.DEFAULT.lstrip("/")).is_file():
        raise HTTPException(503, "missing_default_image")
    return {"status": "ready", "revision": migrations[-1]}


@app.get("/v1/services", response_model=res.Items[res.Service])
def services():
    return {
        "items": [
            {"name": name, "enabled": False, "message": name + "功能暂未开放"}
            for name in ["支付结算", "开发票", "物流", "客服", "售后"]
        ]
    }
