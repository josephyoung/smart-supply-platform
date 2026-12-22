import mimetypes
import os
import secrets
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi.staticfiles import StaticFiles
from psycopg import IntegrityError, OperationalError
from pydantic import ValidationError

from app import contracts as res
from app.api import content, news, pricing, products, tasks
from app.domain import news_card
from app.storage.db import DB, ROOT, one

app = FastAPI(title="智能供应链平台后端", version="1.0.0")


def authorize(
    auth: Annotated[HTTPAuthorizationCredentials | None, Depends(HTTPBearer(auto_error=False))],
):
    expected = os.getenv("SUPPLY_ADMIN_TOKEN")
    if (
        not expected
        or not auth
        or not secrets.compare_digest(auth.credentials.encode(), expected.encode())
    ):
        raise HTTPException(401, "admin_required")


for module in (products, pricing, content, news, tasks):
    if hasattr(module, "public"):
        app.include_router(module.public, tags=["客户"])
    app.include_router(module.admin, prefix="/admin", dependencies=[Depends(authorize)], tags=["货主"])

mimetypes.add_type("image/webp", ".webp")
app.mount("/assets", StaticFiles(directory=ROOT / "assets"), name="assets")


@app.exception_handler(IntegrityError)
async def conflict(request, exc):
    return JSONResponse({"detail": "conflict", "constraint": exc.diag.constraint_name}, 409)


@app.exception_handler(ValidationError)
async def validation(request, exc):
    return JSONResponse(
        {"detail": exc.errors(include_input=False, include_context=False, include_url=False)}, 422
    )


@app.exception_handler(OperationalError)
async def unavailable(request, exc):
    return JSONResponse({"detail": "database_unavailable"}, 503)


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
