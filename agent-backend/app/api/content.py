from datetime import date as Date
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Response, UploadFile

from app import contracts as res
from app.auth.dependencies import admin_router
from app.domain import media
from app.storage.db import DB, Form, Limit, Offset, Text, Version, check, get, many

public = APIRouter()
admin = admin_router()
Single = Literal["intro", "overview"]
Group = Literal["credentials", "strengths", "exhibitions"]
Event = Literal["国内展会", "海外展会", "线上活动"]


class Copy(Form):
    markdown: str
    expected_version: Version


class Item(Form):
    markdown: str
    title: Text
    icon: str | None = None
    sort: int = 0
    date: Date | None = None
    type: Event | None = None
    place: Text | None = None


class Edit(Form):
    expected_version: Version
    markdown: str | None = None
    title: Text | None = None
    icon: str | None = None
    sort: int | None = None
    date: Date | None = None
    type: Event | None = None
    place: Text | None = None


class Preview(Form):
    markdown: str
    lift_cover: bool = False


class Draft(Form):
    markdown: str
    section: str
    title: str = "新建草稿"


@public.get(
    "/media/{ident}",
    response_class=Response,
    responses={200: {"content": {"image/*": {"schema": {"type": "string", "format": "binary"}}}}},
)
def download(ident: UUID, conn: DB):
    row = get(conn, "SELECT mime,data,origin FROM media WHERE id=%s", (ident,))
    headers = {"X-Content-Type-Options": "nosniff"}
    if row["origin"] in ("source", "news-card", "news-preview"):
        # Automatic files are immutable. Reuse the list image in the article view.
        headers["Cache-Control"] = "private, max-age=86400, immutable"
    return Response(bytes(row["data"]), media_type=row["mime"], headers=headers)


@admin.post("/media", status_code=201, response_model=res.Media)
def upload(file: UploadFile, conn: DB):
    return media.save_image(
        conn, file.file.read(media.MAX_BYTES + 1), file.filename or "image", "upload"
    )


@admin.get("/media", response_model=res.MediaLibrary)
def library(conn: DB, offset: Offset = 0, limit: Limit = 100):
    rows = many(
        conn,
        """SELECT id,name,mime,created FROM media WHERE origin='upload'
        ORDER BY created DESC,id LIMIT %s OFFSET %s""",
        (limit, offset),
    )
    return {
        "items": [media.describe(r) for r in rows],
        "default": media.DEFAULT,
        "total": get(conn, "SELECT count(*) AS n FROM media WHERE origin='upload'")["n"],
    }


@admin.get("/media/{ident}/uses", response_model=res.Items[res.Use])
def usage(ident: UUID, conn: DB):
    get(conn, "SELECT 1 FROM media WHERE id=%s", (ident,))
    return {"items": media.uses(conn, ident)}


@admin.delete("/media/{ident}", response_model=res.Deleted)
def remove(ident: UUID, conn: DB, draft: Draft | None = None):
    get(conn, "SELECT id FROM media WHERE id=%s AND origin='upload' FOR UPDATE", (ident,))
    links = media.uses(conn, ident)
    if draft and "/media/" + str(ident) in media.render(conn, draft.markdown)["images"]:
        links.append({"owner": draft.section, "title": draft.title, "draft": True})
    if links:
        raise HTTPException(409, {"code": "media_in_use", "uses": links})
    conn.execute("DELETE FROM media WHERE id=%s", (ident,))
    return {"deleted": True}


@admin.post("/markdown/preview", response_model=res.Markdown)
def preview(body: Preview, conn: DB):
    return media.render(conn, body.markdown, lift_cover=body.lift_cover)


@admin.post("/markdown/import", response_model=res.Imported)
def import_markdown(file: UploadFile, conn: DB):
    if not (file.filename or "").lower().endswith((".md", ".markdown")):
        raise HTTPException(422, "expected_markdown_file")
    raw = file.file.read(2_000_001)
    if len(raw) > 2_000_000:
        raise HTTPException(413, "file_too_large")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeError as exc:
        raise HTTPException(422, "expected_utf8") from exc
    return {"markdown": text, **media.render(conn, text)}


def display(conn, row):
    parsed = media.render(conn, row["markdown"], lift_cover=row["section"] == "strengths")
    return {**row, **parsed, "cover": next(iter(parsed["images"]), None)}


def board(conn):
    groups = {"intro": None, "strengths": [], "credentials": [], "exhibitions": [], "overview": None}
    for row in many(conn, "SELECT * FROM company ORDER BY date DESC NULLS LAST,sort,id"):
        section = row["section"]
        item = display(conn, row)
        if section in ("intro", "overview"):
            groups[section] = item
        else:
            groups[section].append(item)
    groups["counts"] = {k: len(v) for k, v in groups.items() if isinstance(v, list)}
    return groups


@public.get("/v1/company", response_model=res.Board)
@admin.get("/company", response_model=res.Board)
def company(conn: DB):
    return board(conn)


@public.get("/v1/company/exhibitions", response_model=res.Items[res.Section])
def timeline(conn: DB, type: Event | None = None):
    events = board(conn)["exhibitions"]
    return {"items": [e for e in events if type is None or e["type"] == type]}


@admin.get("/company/{section}", response_model=res.Section | res.Page[res.Section])
def section_view(section: Group | Single, conn: DB):
    value = board(conn)[section]
    return {"items": value, "total": len(value)} if isinstance(value, list) else value


@admin.get("/company/{section}/items/{ident}", response_model=res.Section)
@public.get("/v1/company/{section}/{ident}", response_model=res.Section)
def detail(section: Group, ident: int, conn: DB):
    return display(
        conn, get(conn, "SELECT * FROM company WHERE section=%s AND id=%s", (section, ident))
    )


def persist(conn, section, item, old=None):
    if not item.markdown.strip():
        raise HTTPException(422, "markdown_required")
    if section == "exhibitions":
        if not all([item.date, item.type, item.place]):
            raise HTTPException(422, "event_details_required")
    elif any((item.date, item.type, item.place)):
        raise HTTPException(422, "not_an_event")
    parsed = media.render(conn, item.markdown, strict=True)
    fields = (item.title, item.markdown, item.sort, item.icon, item.date, item.type, item.place)
    if old:
        row = get(
            conn,
            """UPDATE company SET title=%s,markdown=%s,sort=%s,icon=%s,date=%s,type=%s,place=%s,
            version=version+1 WHERE id=%s RETURNING *""",
            (*fields, old["id"]),
        )
    else:
        row = get(
            conn,
            """INSERT INTO company(title,markdown,sort,icon,date,type,place,section)
            VALUES(%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *""",
            (*fields, section),
        )
    media.record_links(conn, section, row["id"], item.title, parsed["images"])
    return display(conn, row)


@admin.put("/company/{section}", response_model=res.Section)
def save_single(section: Single, body: Copy, conn: DB):
    row = get(conn, "SELECT * FROM company WHERE section=%s FOR UPDATE", (section,))
    check(row, body.expected_version)
    return persist(
        conn,
        section,
        Item(title="企业简介" if section == "intro" else "业务概况", markdown=body.markdown),
        row,
    )


@admin.post("/company/{section}/items", status_code=201, response_model=res.Section)
def add(section: Group, body: Item, conn: DB):
    return persist(conn, section, body)


@admin.patch("/company/{section}/items/{ident}", response_model=res.Section)
def edit(section: Group, ident: int, body: Edit, conn: DB):
    row = get(conn, "SELECT * FROM company WHERE section=%s AND id=%s FOR UPDATE", (section, ident))
    check(row, body.expected_version)
    values = {k: row[k] for k in Item.model_fields}
    values.update(body.model_dump(exclude_unset=True, exclude={"expected_version"}))
    return persist(conn, section, Item(**values), row)


@admin.delete("/company/{section}/items/{ident}", response_model=res.Deleted)
def delete_item(section: Group, ident: int, expected_version: Version, conn: DB):
    row = get(conn, "SELECT * FROM company WHERE section=%s AND id=%s FOR UPDATE", (section, ident))
    check(row, expected_version)
    media.record_links(conn, section, ident, "", [])
    conn.execute("DELETE FROM company WHERE id=%s", (ident,))
    return {"deleted": True}
