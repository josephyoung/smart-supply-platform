"""Collection mechanics only. Pi selects, verifies and classifies the stories."""

from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from itertools import batched
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from pydantic import ValidationError

from app.agents import news_editor, pi, research
from app.domain import media, news
from app.storage.db import db, lock, many, one

BJ = ZoneInfo("Asia/Shanghai")


def window(conn, job, rule):
    # Scope progress to this source and instruction revision. Only a full
    # non-preview scan can advance it. A forced historical query is independent.
    override = job.get("news_backfill_days")
    previous = one(
        conn,
        """SELECT started,result->'window' AS span,result->'unresolved' AS pending,
        result->>'outcome' AS outcome,result->>'continuation' AS continuation FROM run
        WHERE kind='news' AND target=%s AND version=%s AND prompt_version=%s
        AND NOT preview AND news_backfill_days IS NOT DISTINCT FROM %s
        AND state IN ('done','failed')
        AND result ? 'window' ORDER BY started DESC LIMIT 1""",
        (rule["id"], job["version"], job["prompt_version"], override),
    )
    end = job["started"].astimezone(BJ)
    start = end.date() - timedelta(days=(override or rule["backfill_days"]) - 1)
    mode = "backfill"
    retry = []
    if previous and (not override or previous["outcome"] != "complete"):
        if previous["outcome"] == "complete":
            # Include the previous local calendar day for date-only publications
            # and late indexing. URL/GUID identity prevents duplicates.
            start = previous["started"].astimezone(BJ).date() - timedelta(days=1)
            mode = "incremental"
        else:
            start = date.fromisoformat(previous["span"]["from"])
            retry = previous["pending"] or []
            mode = "resume"
    known = many(
        conn,
        """SELECT title,url FROM article WHERE url IS NOT NULL
        AND (collected_at >= %s OR published_at >= %s OR published_on >= %s)
        ORDER BY collected_at DESC NULLS LAST,id DESC LIMIT 200""",
        (start, start, start),
    )
    return {
        "window": {
            "from": start.isoformat(),
            "until": end.isoformat(),
            "timezone": "Asia/Shanghai",
            "mode": mode,
        },
        "known_articles": known,
        "unresolved": retry,
        "continuation": previous["continuation"] if mode == "resume" else "",
    }


def apply_window(report, span):
    """Compare only dates resolved by Pi, never infer one from text or retrieval time."""
    start = date.fromisoformat(span["from"])
    end = datetime.fromisoformat(span["until"])
    accepted = []
    for item in report.items:
        if item.published_at:
            instant = datetime.fromisoformat(item.published_at)
            in_range = start <= instant.astimezone(BJ).date() and instant <= end
        elif item.published_on:
            in_range = start <= date.fromisoformat(item.published_on) <= end.astimezone(BJ).date()
        else:
            in_range = True
        if in_range:
            accepted.append(item)
        else:
            report.excluded.append(
                {
                    "title": item.title,
                    "url": item.url,
                    "reason": "outside_collection_window",
                    "published": item.published_at or item.published_on,
                }
            )
    report.items = accepted


def renew(job):
    """A feed can span several independent Pi sessions and image batches."""
    with db() as conn:
        return one(
            conn,
            """UPDATE run SET deadline=clock_timestamp()+%s
            WHERE id=%s AND lease=%s AND state='running' RETURNING id""",
            (timedelta(seconds=pi.time_budget() + 240), job["id"], job["lease"]),
        )


def investigate(job, context, rule):
    feed = {}
    duplicates = 0
    if rule["kind"] == "rss":
        entries = research.feed(rule["url"])
        with db() as conn:
            feed = {
                url: entry
                for url, entry in entries.items()
                if not news.existing(conn, rule["id"], entry["id"], url.split("#", 1)[0])
            }
        duplicates = len(entries) - len(feed)
    data = {
        "window": context["window"],
        "items": [],
        "duplicates": duplicates,
        "discovered": duplicates,
        "omitted": [],
        "excluded": [],
        "resolved": [],
        "continuation": "",
        "unresolved": [],
        "recovered": 0,
        "more": False,
        "reason": "",
    }
    raw = pi.Report({})
    assets = []
    # Batching bounds model context, not how many feed entries are considered.
    batches = batched(feed.items(), 20) if rule["kind"] == "rss" else [()]
    for index, chunk in enumerate(batches):
        if index and not renew(job):
            raise pi.ResearchError("lease_lost", raw.calls)
        local = dict(chunk)
        request = {**context, "feed": local} if local else context
        try:
            report, receipt = research.research("industry-news", request, local)
            if report.items:
                if not renew(job):
                    raise pi.ResearchError("lease_lost", receipt.calls)
                news_editor.review(request, report, receipt)
                apply_window(report, context["window"])
        except pi.ResearchError as exc:
            raw.calls.extend(exc.trace)
            data.update(more=True, reason=str(exc))
            data["unresolved"].extend(context["unresolved"])
            data["continuation"] = context.get("continuation") or ""
            break
        raw.calls.extend(receipt.calls)
        raw.pages.update({url: "" for url in receipt.pages})
        raw.elapsed_ms += receipt.elapsed_ms
        raw.startup_ms += receipt.startup_ms
        raw.model_wait_ms += receipt.model_wait_ms
        batch = report.model_dump(mode="json")
        for k in ("items", "unresolved", "omitted", "excluded", "resolved"):
            data[k].extend(batch[k])
        data["discovered"] += report.discovered
        if report.continuation:
            data["continuation"] += report.continuation + "\n"
        data["recovered"] += report.recovered
        data["more"] |= report.more
        if report.repair_error:
            data["repair_error"] = report.repair_error
        if report.reason:
            data["reason"] = report.reason
        if not job["preview"] and report.items:
            with db() as conn:
                known = {
                    item.url
                    for item in report.items
                    if news.existing(
                        conn, rule["id"], local.get(item.url, {}).get("id"), item.url.split("#", 1)[0]
                    )
                }

            def images(item, known=known, local=local, receipt=receipt):
                if item.url in known:
                    return []
                return list(research.illustration(item, local.get(item.url, {}), receipt))

            with ThreadPoolExecutor(max_workers=3) as pool:
                for group in batched(report.items, 12):
                    if not renew(job):
                        raise pi.ResearchError("lease_lost", raw.calls)
                    assets.extend(pool.map(images, group))
    retain_pending(data, context["unresolved"])
    return data, raw, assets, feed


def retain_pending(data, previous):
    """An unmentioned pending link must survive a partial or empty rescan."""
    accounted = {
        row["url"]
        for field in ("items", "unresolved", "excluded", "resolved")
        for row in data[field]
        if isinstance(row.get("url"), str)
    }
    for row in previous:
        url = row.get("url")
        if isinstance(url, str) and url and url not in accounted:
            data["unresolved"].append(row)
            accounted.add(url)
    if data["unresolved"]:
        data["more"] = True


def store_item(conn, job, item, files, feed):
    link = item["url"]
    external = feed.get(link, {}).get("id") or link.split("#")[0]
    existing = news.existing(conn, job["target"], external, link.split("#")[0])
    pictures = []
    if not existing:
        for data in files:
            try:
                pictures.append(media.save_image(conn, data, "news-image", "source")["url"])
            except HTTPException:
                continue
    theme = (
        media.resolve(conn, "assets/" + Path(item.get("theme") or "rack.webp").name) or media.DEFAULT
    )
    cover = pictures[0] if pictures else theme
    body_image = pictures[1] if len(pictures) > 1 else cover
    alt = item["alt"].replace("]", "").replace("\n", " ") if pictures else "平台主题配图"
    markdown = f"## 摘要\n\n{item['summary']}\n\n## 正文\n\n![{alt}]({body_image})\n\n{item['body']}"
    story = news.Story(
        source_id=job["target"],
        external_id=external,
        source_name=item["source_name"],
        title=item["title"],
        url=link,
        published_at=item["published_at"],
        published_on=item.get("published_on"),
        publication_note=item.get("publication_note"),
        category_id=item["category_id"],
        markdown=markdown,
        tags=item["tags"],
        alt=alt,
        visible=item["publish"],
        cover=cover,
    )
    return news.insert(conn, story, agent=True)


def finish(conn, job, result, assets, feed):
    result.setdefault("items", [])
    result.setdefault("duplicates", 0)
    result.setdefault("omitted", [])
    result.setdefault("unresolved", [])
    result.setdefault("discovered", len(result["items"]))
    result.setdefault("recovered", 0)
    result.update(added=0, article_ids=[])
    if not job["preview"] and result["items"]:
        lock(conn, "news")
        for index, (item, files) in enumerate(zip(result["items"], assets, strict=True)):
            try:
                # One malformed Markdown entry must not roll back its siblings.
                with conn.transaction():
                    ident, added = store_item(conn, job, item, files, feed)
            except (HTTPException, ValidationError) as exc:
                code = exc.detail if isinstance(exc, HTTPException) else "invalid_article_fields"
                issue = {"index": index, "reason": code, "url": item["url"], "title": item["title"]}
                result["omitted"].append(issue)
                result["unresolved"].append(issue)
                continue
            result["added"] += int(added)
            result["duplicates"] += int(not added)
            result["article_ids"].append(ident)
    result["omitted_count"] = len(result["omitted"])
    result["excluded_count"] = len(result.get("excluded", []))
    unfinished = bool(result.get("more") or result["omitted"])
    valid = len(result["items"]) if job["preview"] else len(result["article_ids"])
    result["accepted"] = valid
    result["outcome"] = "complete"
    if unfinished:
        result["outcome"] = "partial" if valid else "failed"
        if not valid:
            result["reason"] = (
                result["omitted"][0]["reason"]
                if result["omitted"]
                else result.get("reason") or "incomplete_scan"
            )
            return "failed"
    return "done"
