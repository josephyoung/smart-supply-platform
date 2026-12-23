import hashlib
import json
import re
from datetime import date, datetime
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from pydantic import AwareDatetime, Field, HttpUrl, model_validator

from app.storage.db import Form, Text, as_json, get, lock, one

from . import media, news_card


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


def can_enrich_time(row):
    """Pi can increase the time precision on an untouched automatic story."""
    return row["source_id"] != "manual" and row["version"] == 1 and not row["published_at"]


def publication_display(instant, day):
    """Only actual instants have a time zone. Leave publication dates as printed."""
    if instant:
        if isinstance(instant, str):
            instant = datetime.fromisoformat(instant)
        if instant.tzinfo is not None:
            return instant.astimezone(ZoneInfo("Asia/Shanghai")).strftime("%Y-%m-%d %H:%M")
    return str(day) if day else None


def present(conn, row, detail=True, admin=False):
    text = row["markdown"]
    alt = row["alt"]
    old_card = (
        not admin
        and not row.get("cover_origin")
        and alt == news_card.LABEL
        and automatic_image(conn, row)
    )
    alternatives = [path for value in row["image_alternatives"] if (path := media.resolve(conn, value))]
    if old_card:
        # Stop exposing old title images even before a one-off repair runs.
        # Never rewrite the editor's original Markdown on a read.
        alternatives = [p for p in alternatives if p not in (row["cover"], news_card.DEFAULT)]
        fallback = alternatives[0] if alternatives else news_card.DEFAULT
        alt = "资讯配图" if alternatives else news_card.DEFAULT_ALT
        text = text.replace(image_markup(news_card.LABEL, row["cover"]), image_markup(alt, fallback))
    summary, body = parts(text)
    parsed = media.render(conn, body)
    body_image = next(iter(parsed["images"]), None)
    cover = None if old_card else media.resolve(conn, row["cover"])
    preview = row.get("preview") if cover else None
    if not cover:
        cover = next(
            (p for p in [*parsed["images"], *alternatives] if p != news_card.DEFAULT), news_card.DEFAULT
        )
        if old_card or not alt:
            alt = news_card.DEFAULT_ALT if cover == news_card.DEFAULT else "资讯配图"
    preview = preview or cover
    display = preview if not detail and not admin else cover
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
        )
    }
    item.update(
        alt=alt,
        publication_display=publication_display(row["published_at"], row["published_on"]),
        summary=summary,
        cover=display,
        body_image=body_image or cover,
        image_fallbacks=list(
            dict.fromkeys(
                [display, cover, *parsed["images"], *alternatives, preview, news_card.DEFAULT]
            )
        ),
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


def image_markup(alt, path):
    label = re.sub(r"[\[\]\\\r\n]", " ", alt or "原文配图").strip()
    return f"![{label}]({path})"


def automatic_image(conn, row):
    """Check image ownership separately from edits to text or publication state."""
    if not row or row["source_id"] == "manual" or not row["cover"]:
        return False
    if row.get("cover_origin"):
        return row["cover_origin"] in ("illustration", "default")
    if row["alt"] == news_card.LABEL:
        if row["cover"] == news_card.DEFAULT:
            return True
        return bool(
            one(
                conn,
                "SELECT 1 FROM media WHERE id=%s AND origin='news-card'",
                (media.media_id(row["cover"]),),
            )
        )
    if not row["cover"].startswith("/assets/"):
        return False
    if not (row.get("alt") or "").startswith(("平台主题配图", "平台资料配图")):
        return False
    first = one(
        conn,
        "SELECT payload FROM source_revision WHERE article_id=%s ORDER BY id LIMIT 1",
        (row["id"],),
    )
    return bool(first and first["payload"].get("cover") == row["cover"])


def save_photos(conn, files, *, sources=None):
    paths = []
    for data in files:
        try:
            saved = media.save_image(conn, data, "news-image", "source")
        except HTTPException:
            continue
        if not paths:
            media.save_news_preview(conn, saved["id"], data)
        path = saved["url"]
        paths.append(path)
        if sources is not None and getattr(data, "url", None):
            sources.setdefault(path, data.url)
    return list(dict.fromkeys(paths))


def untouched_source(conn, row):
    """Only a specifically reviewed, unedited source photo can be re-evaluated."""
    if row["source_id"] == "manual" or row["version"] != 1 or row["image_alternatives"]:
        return False
    return bool(
        one(
            conn,
            """SELECT 1 FROM media m JOIN source_revision r ON r.article_id=%s
            WHERE m.id=%s AND m.origin='source' AND r.payload->>'cover'=%s
              AND r.payload->>'markdown'=%s""",
            (row["id"], media.media_id(row["cover"]), row["cover"], row["markdown"]),
        )
    )


def replace_image(conn, row, files, *, use_fallback=False, theme=None, review_source=False, alt=None):
    """Replace only a verified machine-generated slot. Leave all other text untouched."""
    if not automatic_image(conn, row) and not (review_source and untouched_source(conn, row)):
        return False
    old = image_markup(row["alt"], row["cover"])
    _, body = parts(row["markdown"])
    if body.count(old) != 1 or row["markdown"].count(old) != 1:
        return False
    sources = {}
    photos = save_photos(conn, files, sources=sources)
    if photos:
        cover = photos[0]
        alt = alt or "原文配图"
        origin = "source"
    elif use_fallback:
        cover, alt, origin = news_card.fallback(theme)
        # A missing file must not displace existing artwork. An explicit null
        # from the editor, however, clears an unsuitable illustration.
        if theme and origin == "default" and row.get("cover_origin") == "illustration":
            return False
    else:
        return False
    body_image = photos[1] if len(photos) > 1 else cover
    markdown = row["markdown"].replace(old, image_markup(alt, body_image), 1)
    if cover == row["cover"] and markdown == row["markdown"]:
        return False
    paths = validate(conn, markdown, cover)
    changed = conn.execute(
        """UPDATE article SET cover=%s,alt=%s,markdown=%s,image_alternatives=%s,cover_origin=%s,
        updated=now(),version=version+1 WHERE id=%s AND version=%s""",
        (cover, alt, markdown, photos[2:], origin, row["id"], row["version"]),
    )
    if not changed.rowcount:
        raise HTTPException(409, "stale_version")
    media.record_links(conn, "news", row["id"], row["title"], paths + photos[2:], sources=sources)
    return True


def insert(conn, article, *, agent=False, alternatives=(), sources=None, cover_origin=None):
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
            markdown,category_id,tags,cover,alt,visible,image_alternatives,cover_origin)
            VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *""",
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
                list(alternatives),
                cover_origin if agent else "manual",
            ),
        )
        media.record_links(
            conn, "news", row["id"], row["title"], paths + row["image_alternatives"], sources=sources
        )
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


READ = """SELECT a.*,c.name AS category_name,c.enabled AS category_enabled,
    '/media/'||p.id::text AS preview
    FROM article a LEFT JOIN category c ON a.category_id=c.id
    LEFT JOIN media p ON p.preview_of IS NOT NULL AND a.cover='/media/'||p.preview_of::text"""
