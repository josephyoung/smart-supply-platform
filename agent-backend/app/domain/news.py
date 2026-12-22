import hashlib
import json
import re
from datetime import date

from fastapi import HTTPException
from pydantic import AwareDatetime, Field, HttpUrl, model_validator

from app.storage.db import Form, Text, as_json, get, lock, one

from . import media


class Story(Form):
    title: Text
    source_id: Text
    external_id: str | None = None
    url: HttpUrl | None = Field(
        default=None, description="仅 source_id 为 manual 且提供外部条目 ID 的手动稿可省略原文链接"
    )
    source_name: Text
    published_at: AwareDatetime | None = None
    published_on: date | None = None
    publication_note: str | None = None
    category_id: str | None = None
    tags: list[str] = Field(default_factory=list)
    markdown: str = Field(min_length=1, max_length=500000)
    cover: str | None = None
    alt: str = "资讯配图"
    visible: bool = False

    @model_validator(mode="after")
    def validate_origin(self):
        if self.published_on and self.published_at:
            raise ValueError("only_one_publication_time")
        if self.url is None and (self.source_id != "manual" or not (self.external_id or "").strip()):
            raise ValueError("source_url_required")
        return self


def normalize(tags):
    result = {}
    for raw in tags:
        for tag in re.split("[,，、\n]", raw):
            clean = tag.strip().lstrip("#＃").strip()
            if clean:
                result.setdefault(clean.casefold(), clean)
    return list(result.values())


def category(conn, ident, previous=None):
    if not ident:
        return None
    current = one(conn, "SELECT * FROM category WHERE id=%s FOR SHARE", (ident,))
    if not current or (not current["enabled"] and ident != previous):
        raise HTTPException(409, "category_unavailable")
    return ident


def parts(text):
    sections = re.split(r"(?m)^##\s+正文\s*$", text, maxsplit=1)
    if len(sections) == 2:
        return re.sub(r"^##\s+摘要\s*", "", sections[0].strip()), sections[1]
    return text.strip().split("\n\n", 1)[0], text


def validate(conn, text, cover):
    if not text.strip():
        raise HTTPException(422, "markdown_required")
    _, body = parts(text)
    if not media.has_body_text(body):
        raise HTTPException(422, "body_text_required")
    images = media.render(conn, body)["images"]
    if not images:
        raise HTTPException(422, "body_image_required")
    if cover and not media.resolve(conn, cover):
        raise HTTPException(422, "cover_not_found")
    return media.render(conn, text)["images"] + [media.resolve(conn, cover)]


def present(conn, row, detail=True, admin=False):
    text = row["markdown"]
    summary, body = parts(text)
    parsed = media.render(conn, body)
    body_image = next(iter(parsed["images"]), None)
    cover = media.resolve(conn, row["cover"]) or body_image or media.DEFAULT
    item = {
        k: row[k]
        for k in (
            "id",
            "title",
            "category_id",
            "tags",
            "source_name",
            "url",
            "published_at",
            "published_on",
            "collected_at",
            "alt",
        )
    }
    item.update(
        summary=summary,
        cover=cover,
        body_image=body_image or cover,
        image_fallbacks=list(dict.fromkeys([cover, *parsed["images"], media.DEFAULT])),
        category_name=row.get("category_name") or "待分类",
    )
    if detail:
        if not body_image:
            text += f"\n\n![资讯配图]({cover})"
        item.update(markdown=text, html=media.render(conn, text)["html"])
    if admin:
        item["publication_note"] = row["publication_note"]
        item.update({k: row[k] for k in ("source_id", "external_id", "version", "visible", "updated")})
        item["category_enabled"] = row.get("category_enabled")
        if detail:
            item["original_markdown"] = row["markdown"]
    return item


def existing(conn, source_id, external, url):
    return one(
        conn,
        "SELECT * FROM article WHERE (source_id=%s AND external_id=%s) OR url=%s ORDER BY id LIMIT 1",
        (source_id, external, url),
    )


def insert(conn, article, *, agent=False):
    lock(conn, "news")
    url = str(article.url).split("#", 1)[0] if article.url else None
    external = article.external_id or url
    row = existing(conn, article.source_id, external, url)
    if not row:
        paths = validate(conn, article.markdown, article.cover)
        if agent and article.category_id:
            selected = one(
                conn, "SELECT id FROM category WHERE id=%s AND enabled", (article.category_id,)
            )
            if not selected:
                article.category_id = None
        row = get(
            conn,
            """INSERT INTO article(source_id,external_id,url,source_name,title,published_at,published_on,publication_note,
            markdown,category_id,tags,cover,alt,visible) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *""",
            (
                article.source_id,
                external,
                url,
                article.source_name,
                article.title,
                article.published_at,
                article.published_on,
                article.publication_note,
                article.markdown,
                category(conn, article.category_id),
                normalize(article.tags),
                article.cover,
                article.alt,
                article.visible,
            ),
        )
        media.record_links(conn, "news", row["id"], row["title"], paths)
        added = True
    elif article.source_id == "manual" and not agent:
        # 被判重的手工草稿不能成为已有资讯的来源版本。
        return row["id"], False
    else:
        added = False
    raw = article.model_dump(mode="json")
    digest = hashlib.sha256(json.dumps(raw, sort_keys=True).encode()).hexdigest()
    conn.execute(
        """INSERT INTO source_revision(article_id,digest,payload) VALUES(%s,%s,%s)
        ON CONFLICT DO NOTHING""",
        (row["id"], digest, as_json(raw)),
    )
    return row["id"], added


READ = """SELECT a.*,c.name AS category_name,c.enabled AS category_enabled
    FROM article a LEFT JOIN category c ON a.category_id=c.id"""
