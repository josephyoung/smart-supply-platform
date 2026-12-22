import io
from pathlib import Path
from urllib.parse import unquote
from uuid import UUID

from fastapi import HTTPException
from markdown_it import MarkdownIt
from PIL import Image, UnidentifiedImageError

from app.storage.db import ROOT, get, many, one

ASSETS = ROOT / "assets"
DEFAULT = "/assets/rack.webp"
MAX_BYTES = 8 * 1024 * 1024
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
    row = get(
        conn,
        "INSERT INTO media(data,name,mime,origin) VALUES(%s,%s,%s,%s) RETURNING id,name,mime,created",
        (data, Path(name).name[:240], mime, origin),
    )
    return describe(row)


def describe(row):
    path = "/media/" + str(row["id"])
    return {**row, "url": path, "thumbnail": path, "markdown": f"![图片]({path})"}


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


def record_links(conn, owner, ident, title, paths):
    conn.execute("DELETE FROM media_link WHERE owner=%s AND owner_id=%s", (owner, str(ident)))
    for mid in sorted({media_id(p) for p in paths if media_id(p)}):
        get(conn, "SELECT id FROM media WHERE id=%s FOR KEY SHARE", (mid,))
        conn.execute("INSERT INTO media_link VALUES(%s,%s,%s,%s)", (mid, owner, str(ident), title))


def uses(conn, ident):
    return many(
        conn,
        "SELECT owner,owner_id,title FROM media_link WHERE media_id=%s ORDER BY owner,owner_id",
        (ident,),
    )
