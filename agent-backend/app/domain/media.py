import hashlib
import io
from pathlib import Path
from urllib.parse import unquote
from uuid import UUID

from fastapi import HTTPException
from markdown_it import MarkdownIt
from PIL import Image, ImageOps, UnidentifiedImageError

from app.storage.db import ROOT, get, lock, many, one

ASSETS = ROOT / "assets"
DEFAULT = "/assets/rack.webp"
MAX_BYTES = 8 * 1024 * 1024
# Keep already small covers as-is. The customer list requests 15 covers at a time.
NEWS_PREVIEW_BYTES = 96 * 1024
FORMATS = {"PNG": "image/png", "JPEG": "image/jpeg", "WEBP": "image/webp", "GIF": "image/gif"}


def usable_source(data):
    if not data or len(data) > MAX_BYTES:
        return False
    try:
        with Image.open(io.BytesIO(data)) as image:
            if image.format not in FORMATS or image.width * image.height > 25_000_000:
                return False
            if image.width < 96 or image.height < 64:
                return False
            image.load()
        return True
    except (ValueError, OSError, Image.DecompressionBombError):
        return False


def save_image(conn, data, name, origin):
    if len(data) > MAX_BYTES:
        raise HTTPException(413, "image_too_large")
    try:
        with Image.open(io.BytesIO(data)) as image:
            if image.format not in FORMATS or image.width * image.height > 25_000_000:
                raise HTTPException(422, "unsupported_image")
            mime = FORMATS[image.format]
            image.load()
    except (ValueError, UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise HTTPException(422, "undecodable_image") from exc
    if origin in ("news-card", "source"):
        # Share automatic assets only. Uploads keep their own ownership and deletion semantics.
        lock(conn, "news")
        existing = one(
            conn,
            """SELECT id,name,mime,created FROM media
            WHERE origin IN ('source','news-card') AND origin=%s AND sha256(data)=%s
            ORDER BY created,id LIMIT 1""",
            (origin, hashlib.sha256(data).digest()),
        )
        if existing:
            return describe(existing)
    row = get(
        conn,
        "INSERT INTO media(data,name,mime,origin) VALUES(%s,%s,%s,%s) RETURNING id,name,mime,created",
        (data, Path(name).name[:240], mime, origin),
    )
    return describe(row)


def describe(row):
    path = "/media/" + str(row["id"])
    return {**row, "url": path, "thumbnail": path, "markdown": f"![图片]({path})"}


def save_news_preview(conn, ident, data):
    """Optionally attach one smaller list image. Never modify or replace the source bytes."""
    if len(data) <= NEWS_PREVIEW_BYTES or one(
        conn, "SELECT 1 FROM media WHERE preview_of=%s", (ident,)
    ):
        return False
    try:
        with Image.open(io.BytesIO(data)) as image:
            if getattr(image, "is_animated", False):
                return False
            image.thumbnail((960, 720), Image.Resampling.LANCZOS)
            preview = ImageOps.exif_transpose(image)
            out = io.BytesIO()
            preview.save(out, format="WEBP", quality=84, method=4)
    except (ValueError, OSError, Image.DecompressionBombError):
        return False
    if out.tell() >= len(data):
        return False
    result = conn.execute(
        """INSERT INTO media(name,mime,data,origin,preview_of)
        VALUES('news-preview.webp','image/webp',%s,'news-preview',%s)
        ON CONFLICT (preview_of) WHERE preview_of IS NOT NULL DO NOTHING""",
        (out.getvalue(), ident),
    )
    return bool(result.rowcount)


def media_id(path):
    if path and path.startswith("/media/"):
        try:
            return UUID(path[7:])
        except ValueError:
            return None


def resolve(conn, path):
    if not path:
        return None
    path = unquote(path).removeprefix("../智能供应链平台原型/")
    if path.startswith(("assets/", "/assets/")):
        name = path.split("assets/", 1)[1]
        if name == Path(name).name and name.endswith(".webp") and (ASSETS / name).is_file():
            return "/assets/" + name
    ident = media_id(path)
    if ident and one(conn, "SELECT 1 FROM media WHERE id=%s", (ident,)):
        return "/media/" + str(ident)


def image_nodes(tokens):
    for token in tokens:
        if token.type == "image":
            yield token
        elif token.children:
            yield from image_nodes(token.children)


def has_body_text(markdown):
    for block in MarkdownIt().parse(markdown):
        for token in block.children or (block,):
            if token.type in ("text", "code_inline", "code_block", "fence") and token.content.strip():
                return True
    return False


def render(conn, markdown, *, lift_cover=False, strict=False):
    md = MarkdownIt("commonmark", {"html": False}).enable("table")
    tokens = md.parse(markdown)
    images = []
    for token in image_nodes(tokens):
        path = resolve(conn, token.attrGet("src"))
        if not path:
            if strict:
                raise HTTPException(422, "image_not_saved_or_missing")
            token.type = "text"
            token.content = token.content or "图片不可用"
            token.attrs = {}
            continue
        token.attrSet("src", path)
        images.append(path)
        if lift_cover and len(images) == 1:
            token.type = "text"
            token.content = ""
            token.attrs = {}
    for block in tokens:
        for token in block.children or []:
            if token.type == "link_open":
                href = token.attrGet("href")
                if not href.lower().startswith(("http://", "https://")):
                    token.attrSet("href", resolve(conn, href) or "#")
                token.attrSet("rel", "noopener noreferrer")
    return {"html": md.renderer.render(tokens, md.options, {}), "images": images}


def record_links(conn, owner, ident, title, paths, *, sources=None):
    ids = sorted({mid for p in paths if (mid := media_id(p))})
    conn.execute(
        "DELETE FROM media_link WHERE owner=%s AND owner_id=%s AND NOT media_id=ANY(%s::uuid[])",
        (owner, str(ident), ids),
    )
    for mid in ids:
        get(conn, "SELECT id FROM media WHERE id=%s FOR KEY SHARE", (mid,))
        conn.execute(
            """INSERT INTO media_link(media_id,owner,owner_id,title,source_url) VALUES(%s,%s,%s,%s,%s)
            ON CONFLICT (media_id,owner,owner_id) DO UPDATE SET title=excluded.title,
            source_url=coalesce(excluded.source_url,media_link.source_url)""",
            (mid, owner, str(ident), title, (sources or {}).get("/media/" + str(mid))),
        )


def uses(conn, ident):
    return many(
        conn,
        "SELECT owner,owner_id,title FROM media_link WHERE media_id=%s ORDER BY owner,owner_id",
        (ident,),
    )
