import json
import os
from datetime import datetime
from pathlib import Path
from typing import Annotated
from uuid import uuid4
from zoneinfo import ZoneInfo

import psycopg
from dotenv import load_dotenv
from fastapi import Depends, HTTPException
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]
Version = Annotated[int, Field(ge=0)]
Limit = Annotated[int, Field(ge=1, le=200)]
Offset = Annotated[int, Field(ge=0)]


class Form(BaseModel):
    model_config = ConfigDict(extra="forbid")


def today():
    return datetime.now(ZoneInfo("Asia/Shanghai")).date()


def db():
    return psycopg.connect(os.environ["SUPPLY_DSN"], row_factory=dict_row, connect_timeout=6)


def session():
    with db() as conn:
        yield conn


DB = Annotated[psycopg.Connection, Depends(session, scope="function")]


def one(conn, sql, args=()):
    return conn.execute(sql, args).fetchone()


def many(conn, sql, args=()):
    return conn.execute(sql, args).fetchall()


def get(conn, sql, args=()):
    row = one(conn, sql, args)
    if row is None:
        raise HTTPException(404, "record_not_found")
    return row


def check(row, version):
    if (row["version"] if row else 0) != version:
        raise HTTPException(409, "stale_version")


def key():
    return uuid4().hex


def as_json(value):
    return Jsonb(value, dumps=lambda data: json.dumps(data, default=str, ensure_ascii=False))


def lock(conn, resource):
    conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (resource,))


def paginate(items, offset, limit):
    return {"total": len(items), "items": items[offset : offset + limit]}


def apply_migrations(conn):
    """Apply changes inside the caller's transaction so a failed preflight can roll back."""
    lock(conn, "migration")
    conn.execute(
        "CREATE TABLE IF NOT EXISTS migration (name text PRIMARY KEY, applied timestamptz DEFAULT now())"
    )
    for path in sorted((ROOT / "migrations").glob("*.sql")):
        if not one(conn, "SELECT 1 FROM migration WHERE name=%s", (path.name,)):
            conn.execute(path.read_text(encoding="utf8"))
            conn.execute("INSERT INTO migration(name) VALUES (%s)", (path.name,))


def migrate():
    with db() as conn:
        apply_migrations(conn)


if __name__ == "__main__":
    migrate()
