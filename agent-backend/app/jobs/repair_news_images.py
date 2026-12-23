"""Repair automatic news artwork in place. Dry run by default, without a model or web call."""

import argparse
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from itertools import batched

from app.agents import news_images, pi, resources, usage
from app.domain import media, news, news_card
from app.jobs.news_collection import illustrations
from app.storage.db import db, get, lock, many, one


@dataclass
class StoryImage:
    url: str
    title: str
    image_urls: list[str]
    alt: str = "原文配图"
    delivery: str = "final"
    image_note: str | None = None


def targets(conn, generic):
    default = (media.ASSETS / news_card.DEFAULT.removeprefix("/assets/")).read_bytes()
    rows = many(
        conn,
        """SELECT a.* FROM article a
        WHERE a.source_id<>'manual' AND a.url IS NOT NULL AND (
            (a.id=ANY(%s::bigint[]) AND a.version=1) OR a.cover LIKE '/assets/%%' OR
            EXISTS(SELECT 1 FROM media m WHERE m.origin='news-card'
                AND a.cover='/media/'||m.id::text AND sha256(m.data)=%s))
        ORDER BY a.id""",
        (list(generic), hashlib.sha256(default).digest()),
    )
    return [
        row
        for row in rows
        if news.automatic_image(conn, row)
        or (row["id"] in generic and news.untouched_source(conn, row))
    ]


def _page(item):
    # Historical runs retain selected references, not the full publisher HTML.
    # Retrieve only this stored article and never trust a proposed image URL on its own.
    url = news_images.absolute(item.url, item.url)
    if not url:
        return [], "invalid_url"
    try:
        html = resources.fetch(url)
        return news_images.discover(
            getattr(html, "url", url), {}, html.decode("utf-8", "replace")
        ), None
    except news_images.ERRORS as exc:
        return [], type(exc).__name__


def _repair(rows, generic):
    with db() as conn:
        controls = get(conn, "SELECT token_budget FROM collection_settings WHERE id")
        usage.inherit({}, controls["token_budget"])
        choices = many(
            conn,
            """SELECT DISTINCT ON (item->>'url') item->>'url' AS url, item->'image_urls' AS urls
            FROM run, LATERAL jsonb_array_elements(
                CASE WHEN jsonb_typeof(result->'items')='array' THEN result->'items' ELSE '[]' END
            ) item
            WHERE kind='news' AND state='done' AND NOT preview AND item->>'url'=ANY(%s)
            AND jsonb_typeof(item->'image_urls')='array'
            ORDER BY item->>'url',created DESC""",
            ([row["url"] for row in rows],),
        )
    previous = {entry["url"]: entry["urls"] or [] for entry in choices}
    items = [
        StoryImage(
            row["url"], row["title"], [] if row["id"] in generic else previous.get(row["url"], [])
        )
        for row in rows
    ]
    catalog = news_images.Catalog()
    with ThreadPoolExecutor(max_workers=3) as pool:
        for item, row, (options, issue) in zip(items, rows, pool.map(_page, items), strict=True):
            catalog.images[item.url] = options
            if issue:
                catalog.issues[item.url] = [issue]
                catalog.text_only.add(item.url)
            if row["id"] in generic:
                catalog.issues.setdefault(item.url, []).append("confirmed_generic_publisher_badge")
    files = illustrations(None, items, catalog, set(), pi.Report({}))
    results = []
    with db() as conn:
        lock(conn, "news")
        usage.persist(conn)
        for row, item, photos in zip(rows, items, files, strict=True):
            current = one(conn, "SELECT * FROM article WHERE id=%s FOR UPDATE", (row["id"],))
            changed = bool(
                current
                and current["version"] == row["version"]
                and news.replace_image(
                    conn,
                    current,
                    photos,
                    render_card=True,
                    review_source=row["id"] in generic,
                    alt=item.alt,
                )
            )
            results.append(
                {
                    "id": row["id"],
                    "result": ("source" if photos else "news-card") if changed else "preserved",
                    "candidates": len(catalog.images[item.url]),
                    "reason": item.image_note,
                    "issues": catalog.issues.get(item.url, []),
                }
            )
    return results


def repair(*, apply=False, generic=()):
    with db() as conn:
        rows = targets(conn, generic)
    if not apply:
        return [{"id": row["id"], "result": "pending"} for row in rows]
    if not news_card.font_path():
        raise RuntimeError("news_font_unavailable")
    results = []
    for group in batched(rows, 12):
        with usage.measure():
            results.extend(_repair(group, generic))
    return results


def previews(*, apply=False):
    """Build missing list sizes from saved source files. No network, Pi or article edits."""
    with db() as conn:
        rows = many(
            conn,
            """SELECT m.id FROM media m WHERE m.origin='source' AND length(m.data)>%s
            AND EXISTS(SELECT 1 FROM article a WHERE a.cover='/media/'||m.id::text)
            AND NOT EXISTS(SELECT 1 FROM media p WHERE p.preview_of=m.id)""",
            (media.NEWS_PREVIEW_BYTES,),
        )
        count = 0
        if apply:
            for row in rows:
                data = get(conn, "SELECT data FROM media WHERE id=%s", (row["id"],))["data"]
                count += media.save_news_preview(conn, row["id"], data)
    return {"candidates": len(rows), "created": count}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--previews", action="store_true", help="Only create local display sizes")
    mode.add_argument(
        "--generic",
        type=int,
        action="append",
        default=[],
        help="Also recheck an unedited automatic source confirmed to be a site badge",
    )
    args = parser.parse_args()
    result = (
        previews(apply=args.apply) if args.previews else repair(apply=args.apply, generic=args.generic)
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
