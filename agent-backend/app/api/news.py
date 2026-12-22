from datetime import date
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import AwareDatetime, Field

from app import contracts as res
from app.domain import media, news, news_card
from app.storage.db import DB, Form, Limit, Offset, Text, Version, check, get, key, lock, many

admin = APIRouter()
public = APIRouter()


class Category(Form):
    name: Text
    description: str = ""
    sort: int | None = Field(None, ge=0)
    enabled: bool = True


class CategoryEdit(Form):
    expected_version: Version
    name: Text | None = None
    description: str | None = None
    sort: int | None = Field(None, ge=0)
    enabled: bool | None = None


class Edit(Form):
    expected_version: Version
    published_at: AwareDatetime | None = None
    published_on: date | None = None
    publication_note: str | None = None
    title: Text | None = None
    category_id: str | None = None
    tags: list[str] | None = None
    markdown: str | None = None
    cover: str | None = None
    alt: str | None = None


class Visibility(Form):
    expected_version: Version
    visible: bool


def assert_name(name):
    if name in {"全部", "全部分类", "待分类"}:
        raise HTTPException(422, "reserved_category_name")


@admin.get("/news-categories", response_model=res.Items[res.Stats])
def categories(conn: DB):
    return {
        "items": many(
            conn,
            """SELECT c.*, count(a.id) AS total,
        count(a.id) FILTER (WHERE visible) AS published_count FROM category c
        LEFT JOIN article a ON a.category_id=c.id GROUP BY c.id ORDER BY sort,seq""",
        )
    }


@public.get("/v1/news/categories", response_model=res.Items[res.CategoryName])
@admin.get("/news-categories/preview", response_model=res.Items[res.CategoryName])
def navigation(conn: DB):
    entries = many(
        conn,
        """SELECT id,name FROM category c WHERE enabled AND EXISTS
        (SELECT 1 FROM article a WHERE a.visible AND a.category_id=c.id) ORDER BY sort,seq""",
    )
    return {"items": [{"id": "all", "name": "全部"}, *entries]}


@admin.post("/news-categories", status_code=201, response_model=res.Category)
def add_category(body: Category, conn: DB):
    lock(conn, "news")
    assert_name(body.name)
    return get(
        conn,
        """INSERT INTO category(id,name,description,sort,enabled)
        VALUES(%s,%s,%s,coalesce(%s,(SELECT coalesce(max(sort),0)+10 FROM category)),%s) RETURNING *""",
        (key(), body.name, body.description, body.sort, body.enabled),
    )


@admin.patch("/news-categories/{ident}", response_model=res.Category)
def edit_category(ident: str, body: CategoryEdit, conn: DB):
    lock(conn, "news")
    row = get(conn, "SELECT * FROM category WHERE id=%s FOR UPDATE", (ident,))
    check(row, body.expected_version)
    values = {**row, **body.model_dump(exclude_none=True)}
    assert_name(values["name"])
    return get(
        conn,
        """UPDATE category SET name=%(name)s,description=%(description)s,sort=%(sort)s,
        enabled=%(enabled)s,version=version+1 WHERE id=%(id)s RETURNING *""",
        values,
    )


@admin.delete("/news-categories/{ident}", response_model=res.Migrated)
def delete_category(ident: str, expected_version: Version, conn: DB, target_id: str | None = None):
    lock(conn, "news")
    check(get(conn, "SELECT * FROM category WHERE id=%s FOR UPDATE", (ident,)), expected_version)
    count = get(conn, "SELECT count(*) AS n FROM article WHERE category_id=%s", (ident,))["n"]
    if count:
        targets = many(
            conn, "SELECT id,name FROM category WHERE id<>%s AND enabled ORDER BY sort,seq", (ident,)
        )
        if target_id not in [t["id"] for t in targets]:
            raise HTTPException(
                409,
                {
                    "code": "migration_required" if targets else "no_enabled_target",
                    "count": count,
                    "targets": targets,
                },
            )
        conn.execute(
            "UPDATE article SET category_id=%s,version=version+1,updated=now() WHERE category_id=%s",
            (target_id, ident),
        )
    conn.execute("DELETE FROM category WHERE id=%s", (ident,))
    return {"migrated": count, "deleted": True}


def listing(conn, admin, category_id, visible, order, offset, limit):
    clauses = []
    args = []
    if visible is not None:
        clauses.append("a.visible=%s")
        args.append(visible)
    if category_id in ("unclassified", ""):
        clauses.append("category_id IS NULL")
    elif category_id and category_id != "all":
        clauses.append("category_id=%s")
        args.append(category_id)
        if not admin:
            clauses.append("c.enabled")
    where = " WHERE " + " AND ".join(clauses) if clauses else ""
    direction = "ASC" if order == "asc" else "DESC"
    rows = many(
        conn,
        news.READ
        + where
        + f""" ORDER BY
            coalesce((a.published_at AT TIME ZONE 'Asia/Shanghai')::date,a.published_on)
            {direction} NULLS LAST,a.published_at {direction} NULLS LAST,a.id LIMIT %s OFFSET %s""",
        (*args, limit, offset),
    )
    total = get(conn, "SELECT count(*) AS n FROM (" + news.READ + where + ") matches", args)["n"]
    return {"items": [news.present(conn, r, False, admin) for r in rows], "total": total}


@admin.get("/news", response_model=res.Page[res.Managed])
def all_news(
    conn: DB,
    category_id: str | None = None,
    visible: bool | None = None,
    order: Literal["desc", "asc"] = "desc",
    offset: Offset = 0,
    limit: Limit = 50,
):
    return listing(conn, True, category_id, visible, order, offset, limit)


@public.get("/v1/news", response_model=res.Page[res.Summary])
def published(conn: DB, category_id: str | None = None, offset: Offset = 0, limit: Limit = 50):
    return listing(conn, False, category_id, True, "desc", offset, limit)


@public.get("/v1/news/{ident}", response_model=res.Article)
def detail(ident: int, conn: DB):
    return news.present(conn, get(conn, news.READ + " WHERE a.id=%s AND visible", (ident,)))


@admin.get("/news/{ident}", response_model=res.Editor)
def manage(ident: int, conn: DB):
    return news.present(conn, get(conn, news.READ + " WHERE a.id=%s", (ident,)), admin=True)


@admin.post("/news", response_model=res.Ingested)
def ingest(body: news.Story, conn: DB):
    ident, added = news.insert(conn, body)
    return {**manage(ident, conn), "added": added}


@admin.patch("/news/{ident}", response_model=res.Editor)
def edit(ident: int, body: Edit, conn: DB):
    lock(conn, "news")
    row = get(conn, "SELECT * FROM article WHERE id=%s FOR UPDATE", (ident,))
    check(row, body.expected_version)
    values = {**row, **body.model_dump(exclude_unset=True)}
    if body.published_at and body.published_on:
        raise HTTPException(422, "only_one_publication_time")
    if body.published_at:
        values["published_on"] = None
    elif body.published_on:
        values["published_at"] = None
    if (values["published_at"], values["published_on"]) != (row["published_at"], row["published_on"]):
        values["publication_note"] = body.publication_note
    if not values["title"] or values["tags"] is None or not values["markdown"]:
        raise HTTPException(422, "missing_article_fields")
    if (
        values["title"] != row["title"]
        and values["cover"] == row["cover"]
        and values["alt"] == row["alt"] == news_card.LABEL
        and news.automatic_image(conn, row)
    ):
        old = news.image_markup(row["alt"], row["cover"])
        if values["markdown"].count(old) == 1 and old in news.parts(values["markdown"])[1]:
            values["cover"] = news_card.save(conn, values["title"], row["source_name"])
            values["markdown"] = values["markdown"].replace(
                old, news.image_markup(row["alt"], values["cover"]), 1
            )
    paths = news.validate(conn, values["markdown"], values["cover"])
    if values["image_alternatives"] and (
        values["cover"] != row["cover"]
        or (
            values["markdown"] != row["markdown"]
            and paths[:-1] != media.render(conn, row["markdown"])["images"]
        )
    ):
        values["image_alternatives"] = []
    values["category_id"] = news.category(conn, values["category_id"], row["category_id"])
    values["tags"] = news.normalize(values["tags"])
    conn.execute(
        """UPDATE article SET title=%(title)s,markdown=%(markdown)s,tags=%(tags)s,
        published_at=%(published_at)s,published_on=%(published_on)s,publication_note=%(publication_note)s,
        category_id=%(category_id)s,cover=%(cover)s,alt=%(alt)s,
        image_alternatives=%(image_alternatives)s,updated=now(),version=version+1
        WHERE id=%(id)s""",
        values,
    )
    media.record_links(conn, "news", ident, values["title"], paths + values["image_alternatives"])
    return manage(ident, conn)


@admin.put("/news/{ident}/visibility", response_model=res.Editor)
def visibility(ident: int, body: Visibility, conn: DB):
    lock(conn, "news")
    row = get(conn, "SELECT * FROM article WHERE id=%s FOR UPDATE", (ident,))
    check(row, body.expected_version)
    if body.visible:
        news.validate(conn, row["markdown"], row["cover"])
    conn.execute(
        "UPDATE article SET visible=%s,version=version+1,updated=now() WHERE id=%s",
        (body.visible, ident),
    )
    return manage(ident, conn)
