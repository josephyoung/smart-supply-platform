"""Lease one research task at a time. Never hold a database transaction while calling Pi."""

import argparse
import logging
import time
from datetime import timedelta
from pathlib import Path

import httpx
import psycopg
from fastapi import HTTPException

from app.agents import pi, research
from app.api.tasks import schedule
from app.domain import media, news
from app.domain.prices import AREAS, adopted
from app.storage.db import as_json, db, lock, many, one, today


def claim():
    with db() as conn:
        return one(
            conn,
            """UPDATE run SET state='running',lease=gen_random_uuid(),attempts=attempts+1,
            deadline=now()+%s,started=clock_timestamp() WHERE id=(
             SELECT id FROM run WHERE state='queued' OR (state='running' AND deadline<now())
             ORDER BY created FOR UPDATE SKIP LOCKED LIMIT 1) RETURNING *""",
            (timedelta(seconds=pi.time_budget() + 240),),
        )


def settings(conn, job):
    market = job["kind"] == "market"
    if market:
        row = one(conn, "SELECT * FROM market_rule WHERE region=%s FOR SHARE", (job["target"],))
        item = one(
            conn,
            "SELECT sku,name,series,unit,specs FROM product WHERE sku=%s AND active FOR SHARE",
            (job["sku"],),
        )
        if not item:
            return None
    else:
        row = one(conn, "SELECT * FROM news_source WHERE id=%s FOR SHARE", (job["target"],))
    if not row or not row["enabled"] or row["version"] != job["version"]:
        return None
    return (row, item if market else None)


def prepare(job):
    with db() as conn:
        spec = settings(conn, job)
        if not spec:
            return None
        rule, item = spec
        if item:
            prev = one(
                conn,
                """SELECT evidence->'quote'->>'url' AS url FROM observation
                WHERE sku=%s AND region=%s AND state='quoted' ORDER BY id DESC LIMIT 1""",
                (job["sku"], job["target"]),
            )
            context = {
                "product": item,
                "region": AREAS[rule["region"]],
                "instruction": rule["instruction"],
                "previous_url": prev and prev["url"],
            }
        else:
            context = {
                "source": rule["name"],
                "kind": rule["kind"],
                "url": rule["url"],
                "instruction": rule["instruction"],
                "categories": many(
                    conn, "SELECT id,name,description FROM category WHERE enabled ORDER BY sort,seq"
                ),
                "themes": ["rack.webp", "inspection.webp", "warehouse.webp", "exhibit.webp"],
                "limit": 3,
            }
    return rule, item, context


def investigate(job, context, rule):
    feed = {}
    if job["kind"] == "market":
        report, raw = research.research("gpu-reference-price", context)
        return report.model_dump(mode="json"), raw, [], {}
    if rule["kind"] == "rss":
        feed = research.feed(rule["url"])
        with db() as conn:
            context["feed"] = {
                url: entry
                for url, entry in feed.items()
                if not news.existing(conn, rule["id"], entry["id"], url)
            }
        if not context["feed"]:
            return {"items": [], "duplicates": len(feed)}, pi.Report({}), [], feed
        context["feed"] = dict(list(context["feed"].items())[:6])
    report, raw = research.research("industry-news", context, feed)
    assets = []
    if not job["preview"]:
        for item in report.items[: context["limit"]]:
            assets.append(list(research.illustration(item, feed.get(item.url, {}), raw)))
    return report.model_dump(mode="json"), raw, assets, feed


def store_news(conn, job, items, assets, feed):
    lock(conn, "news")
    added = 0
    article_ids = []
    for item, files in zip(items, assets):
        link = item["url"]
        external = feed.get(link, {}).get("id") or link.split("#")[0]
        saved = news.existing(conn, job["target"], external, link.split("#")[0])
        pictures = []
        if not saved:
            for data in files:
                try:
                    pictures.append(media.save_image(conn, data, "news-image", "source")["url"])
                except HTTPException:
                    continue
        theme = (
            media.resolve(conn, "assets/" + Path(item.get("theme") or "rack.webp").name)
            or media.DEFAULT
        )
        cover = pictures[0] if pictures else theme
        body_image = pictures[1] if len(pictures) > 1 else cover
        alt = item["alt"].replace("]", "").replace("\n", " ")
        markdown = (
            f"## 摘要\n\n{item['summary']}\n\n## 正文\n\n![{alt}]({body_image})\n\n{item['body']}"
        )
        article = news.Story(
            source_id=job["target"],
            external_id=external,
            source_name=item["source_name"],
            title=item["title"],
            url=link,
            published_at=item["published_at"],
            category_id=item["category_id"],
            markdown=markdown,
            tags=item["tags"],
            alt=alt,
            visible=item["publish"],
            cover=cover,
        )
        ident, new = news.insert(conn, article, agent=True)
        added += int(new)
        article_ids.append(ident)
    return {"added": added, "duplicates": len(article_ids) - added, "article_ids": article_ids}


def finish(job, prepared, result, started, assets=None, feed=None, failed=False):
    persisting = time.monotonic()
    with db() as conn:
        owned = one(
            conn,
            "SELECT * FROM run WHERE id=%s AND lease=%s AND state='running' FOR UPDATE",
            (job["id"], job["lease"]),
        )
        if not owned:
            return
        current = settings(conn, job)
        state = "failed" if failed else "done"
        if not current or not prepared or current[1] != prepared[1]:
            state = "cancelled"
            result = {"reason": "configuration_changed"}
        elif not job["preview"]:
            if job["kind"] == "market":
                last = one(
                    conn,
                    """SELECT 1 FROM observation WHERE sku=%s AND region=%s AND collected_at>%s""",
                    (job["sku"], job["target"], job["started"]),
                )
                if not last:
                    fx = adopted(conn, today())
                    result["fx_at_collection"] = fx
                    currency = (result.get("quote") or {}).get("currency")
                    if currency and currency not in ("CNY", "USD"):
                        result["cross_at_collection"] = one(
                            conn,
                            "SELECT * FROM cross_rate WHERE day=%s AND currency=%s",
                            (fx["day"], currency),
                        )
                    conn.execute(
                        """INSERT INTO observation(sku,region,rule_version,state,evidence,expires)
                    VALUES(%s,%s,%s,%s,%s,clock_timestamp()+%s)""",
                        (
                            job["sku"],
                            job["target"],
                            job["version"],
                            "failed" if failed else result["status"],
                            as_json(result),
                            timedelta(hours=current[0]["valid_hours"]),
                        ),
                    )
            elif not failed:
                changes = store_news(conn, job, result["items"], assets, feed)
                if not result["items"]:
                    changes["duplicates"] = result.get("duplicates", 0)
                result.update(changes)
        result.update(
            elapsed_ms=round((time.monotonic() - started) * 1000),
            persistence_ms=round((time.monotonic() - persisting) * 1000),
            queued_ms=round((job["started"] - job["created"]).total_seconds() * 1000),
        )
        conn.execute(
            """UPDATE run SET state=%s,result=%s,finished=clock_timestamp(),lease=NULL,
            deadline=NULL WHERE id=%s""",
            (state, as_json(result), job["id"]),
        )


def once():
    job = claim()
    if not job:
        return False
    started = time.monotonic()
    prepared = prepare(job)
    if not prepared:
        finish(job, None, {}, started)
        return True
    rule, item, context = prepared
    try:
        result, raw, assets, feed = investigate(job, context, rule)
        result.update(
            calls=raw.calls,
            pi_elapsed_ms=raw.elapsed_ms,
            search_ms=sum(
                c.get("duration_ms") or 0 for c in raw.calls if c["tool"].endswith("web_search_exa")
            ),
            fetch_ms=sum(
                c.get("duration_ms") or 0 for c in raw.calls if c["tool"].endswith("web_fetch_exa")
            ),
            startup_ms=raw.startup_ms,
            model_wait_ms=raw.model_wait_ms,
            skill="gpu-reference-price" if item else "industry-news",
        )
        finish(job, prepared, result, started, assets, feed)
    except (
        pi.ResearchError,
        ValueError,
        KeyError,
        HTTPException,
        OSError,
        psycopg.Error,
        httpx.HTTPError,
    ) as exc:
        reason = str(exc) if isinstance(exc, pi.ResearchError) else type(exc).__name__
        logging.getLogger(__name__).warning("Job %s failed: %s", job["id"], reason)
        finish(
            job, prepared, {"reason": reason, "calls": getattr(exc, "trace", [])}, started, failed=True
        )
    return True


def tick():
    with db() as conn:
        for kind in ("market", "news"):
            schedule(conn, kind, due_only=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--once", action="store_true", help="Process one queued job without scheduling")
    args = parser.parse_args()
    if args.once:
        once()
    else:
        while True:
            tick()
            if not once():
                time.sleep(5)
