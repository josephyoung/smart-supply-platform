"""Collection mechanics only. Pi selects, verifies and classifies the stories."""

import hashlib
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from itertools import batched
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from psycopg import DataError, IntegrityError
from pydantic import ValidationError

from app.agents import bulletin, news_images, pi, resources
from app.agents.runtime import Attachment
from app.domain import news, news_card
from app.jobs.scheduling import can_continue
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
        WHERE kind='news' AND target=%s AND version BETWEEN %s AND %s AND prompt_version BETWEEN %s AND %s
        AND NOT preview AND news_backfill_days IS NOT DISTINCT FROM %s
        AND state IN ('done','failed')
        AND result ? 'window' ORDER BY started DESC LIMIT 1""",
        (
            rule["id"],
            rule["scan_version"],
            job["version"],
            rule["prompt_scan_version"],
            job["prompt_version"],
            override,
        ),
    )
    end = job["started"].astimezone(BJ)
    # A follow-up requested by Pi belongs to the exact same task and time span.
    attempt = job.get("result") or {}
    if attempt.get("window"):
        previous = {
            "span": attempt["window"],
            "pending": attempt.get("unresolved", []),
            "continuation": attempt.get("continuation"),
            "outcome": "partial",
        }
        end = datetime.fromisoformat(attempt["window"]["until"])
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
        """SELECT title,url,published_at,published_on FROM article WHERE url IS NOT NULL
        AND (collected_at >= %s OR published_at >= %s OR published_on >= %s)
        ORDER BY collected_at DESC NULLS LAST,id DESC""",
        (start, start, start),
    )
    return {
        "window": {
            "from": start.isoformat(),
            "until": end.isoformat(),
            "timezone": "Asia/Shanghai",
            "mode": mode,
        },
        "known_articles": Attachment(known),
        "unresolved": retry,
        "continuation": previous["continuation"] if mode == "resume" else "",
        "excluded": attempt.get("excluded", []),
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


def shared_covers(files):
    """Surface identical files at different URLs to Pi, without deciding their relevance."""
    owners = {}
    for link, photos in files.items():
        if photos:
            owners.setdefault(hashlib.sha256(photos[0]).digest(), set()).add(link)
    if not owners:
        return set()
    with db() as conn:
        matches = many(
            conn,
            """SELECT DISTINCT sha256(m.data) AS digest, a.url
            FROM media m JOIN article a ON a.cover='/media/'||m.id::text
            WHERE m.origin='source'
              AND sha256(m.data)=ANY(%s::bytea[])""",
            (list(owners),),
        )
    for match in matches:
        owners[match["digest"]].add(match["url"])
    return {url for urls in owners.values() if len(urls) > 1 for url in urls}


def illustrations(job, items, catalog, known, raw):
    """Download Pi's choices, then batch only unresolved photo decisions."""
    files = {}
    pending = [item for item in items if item.url not in known]
    cache = {}

    def download(item):
        return item.url, list(resources.illustration(item, catalog, cache.setdefault(item.url, {})))

    with ThreadPoolExecutor(max_workers=3) as pool:
        for group in batched(pending, 12):
            if job and not renew(job):
                raise pi.ResearchError("lease_lost", raw.calls)
            files.update(pool.map(download, group))
        shared = shared_covers(files)
        for url in shared.intersection(files):
            catalog.issues.setdefault(url, []).append("same_cover_on_different_articles")
        unresolved = [
            item
            for item in pending
            if item.url in shared
            or (
                not files[item.url]
                and (item.image_urls or (item.delivery == "final" and not item.image_note))
                and (catalog.images.get(item.url) or item.url in catalog.text_only)
            )
        ]
        for group in batched(unresolved, 12):
            if job and not renew(job):
                raise pi.ResearchError("lease_lost", raw.calls)
            receipt = news_images.review(group, catalog)
            raw.calls.extend(receipt.calls)
            raw.elapsed_ms += receipt.elapsed_ms
            raw.model_wait_ms += receipt.model_wait_ms
            raw.startup_ms += receipt.startup_ms
            raw.pages.update({url: "" for url in receipt.pages})
            retry = [item for item in group if item.url in catalog.reviewed]
            files.update(pool.map(download, retry))
    return [files.get(item.url, []) for item in items]


def investigate(job, context, rule):
    feed = {}
    duplicates = 0
    if rule["kind"] == "rss":
        entries = resources.feed(rule["url"])
        with db() as conn:
            for url, entry in entries.items():
                existing = news.existing(conn, rule["id"], entry["id"], url.split("#", 1)[0])
                # A later feed edition may supply the original after a text-only release.
                if (
                    not existing
                    or (entry["images"] and news.automatic_image(conn, existing))
                    or (entry.get("published") and news.can_enrich_time(existing))
                ):
                    feed[url] = entry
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
            report, receipt = bulletin.collect(request, local)
            if report.items:
                if not renew(job):
                    raise pi.ResearchError("lease_lost", receipt.calls)
                catalog = bulletin.prepare_news(request, report, receipt, local)
                apply_window(report, context["window"])
        except pi.ResearchError as exc:
            raw.calls.extend(exc.trace)
            raw.skill_revision = exc.skill_revision or raw.skill_revision
            data.update(more=True, reason=str(exc))
            if exc.detail:
                data["agent_reason"] = exc.detail
            if not data["continuation"]:
                data["continuation"] = context.get("continuation") or ""
            break
        raw.skill_revision = receipt.skill_revision
        raw.interrupted |= receipt.interrupted
        raw.calls.extend(receipt.calls)
        raw.pages.update({url: "" for url in receipt.pages})
        raw.elapsed_ms += receipt.elapsed_ms
        raw.startup_ms += receipt.startup_ms
        raw.model_wait_ms += receipt.model_wait_ms
        data["discovered"] += report.discovered
        if report.continuation:
            data["continuation"] += report.continuation + "\n"
        data["recovered"] += report.recovered
        data["more"] |= report.more
        if report.request_followup and report.more:
            data["request_followup"] = True
        if report.repair_error:
            data["repair_error"] = report.repair_error
        if report.reason:
            data["reason"] = report.reason
        if not job["preview"] and report.items:
            with db() as conn:
                known = {
                    item.url
                    for item in report.items
                    if (
                        row := news.existing(
                            conn,
                            rule["id"],
                            local.get(item.url, {}).get("id"),
                            item.url.split("#", 1)[0],
                        )
                    )
                    and not news.automatic_image(conn, row)
                }

            assets.extend(illustrations(job, report.items, catalog, known, raw))
        batch = report.model_dump(mode="json")
        for item in batch["items"]:
            if issues := catalog.issues.get(item["url"]):
                item["image_issues"] = issues
        for k in ("items", "unresolved", "omitted", "excluded", "resolved"):
            data[k].extend(batch[k])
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
    alternatives = []
    sources = {}
    if existing:
        if (
            news.can_enrich_time(existing)
            and existing["source_id"] == job["target"]
            and existing["url"] == link.split("#")[0]
            and (
                item.get("published_at") or (item.get("published_on") and not existing["published_on"])
            )
        ):
            conn.execute(
                """UPDATE article SET published_at=%s,published_on=%s,publication_note=%s,
                version=version+1,updated=now() WHERE id=%s AND version=1""",
                (
                    item.get("published_at"),
                    item.get("published_on"),
                    item.get("publication_note"),
                    existing["id"],
                ),
            )
            existing = news.existing(conn, job["target"], external, link.split("#")[0])
        if files and news.replace_image(conn, existing, files, alt=item.get("alt")):
            existing = news.existing(conn, job["target"], external, link.split("#")[0])
            item["image_origin"] = "source"
        else:
            item["image_origin"] = "preserved"
        # Keep recording incoming source revisions without replacing the owner's edits.
        cover = existing["cover"]
        alt = existing["alt"] or "资讯配图"
        body_image = news.present(conn, existing, False)["body_image"]
    else:
        pictures = news.save_photos(conn, files, sources=sources)
        cover = pictures[0] if pictures else news_card.save(conn, item["title"], item["source_name"])
        body_image = pictures[1] if len(pictures) > 1 else cover
        alternatives = pictures[2:]
        alt = (item.get("alt") or "原文配图") if pictures else news_card.LABEL
        item["image_origin"] = "source" if pictures else "news-card"
    if item["image_origin"] == "source":
        item["saved_image_urls"] = [data.url for data in files if getattr(data, "url", None)]
    markdown = f"## 摘要\n\n{item['summary']}\n\n## 正文\n\n{news.image_markup(alt, body_image)}\n\n{item['body']}"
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
    return news.insert(conn, story, agent=True, alternatives=alternatives, sources=sources)


def finish(conn, job, result, assets, feed):
    result.setdefault("items", [])
    result.setdefault("duplicates", 0)
    result.setdefault("omitted", [])
    result.setdefault("unresolved", [])
    result.setdefault("discovered", len(result["items"]))
    result.setdefault("recovered", 0)
    result.update(added=0, article_ids=[])
    for item in result["items"]:
        item["publication_display"] = news.publication_display(
            item.get("published_at"), item.get("published_on")
        )
    if not job["preview"] and result["items"]:
        lock(conn, "news")
        for index, (item, files) in enumerate(zip(result["items"], assets, strict=True)):
            try:
                # One malformed Markdown entry must not roll back its siblings.
                with conn.transaction():
                    ident, added = store_item(conn, job, item, files, feed)
            except (HTTPException, ValidationError, DataError, IntegrityError) as exc:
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


def continuation_state(job, result, state, context):
    """Continue an unfinished scan without losing the first delivery or saving it twice."""
    cursor = (result.get("continuation") or "").strip()
    if (
        can_continue(job)
        and result.get("more")
        and cursor
        and cursor != (context.get("continuation") or "").strip()
        and (state == "failed" or result.get("request_followup") or result.get("interrupted"))
    ):
        state = "queued"

    prior = job.get("result") or {}
    if not prior.get("accepted"):
        return state
    # First delivery was committed before requeuing. Merge receipts, not DB writes.
    for key in ("read_urls", "article_ids"):
        result[key] = list(dict.fromkeys([*prior.get(key, []), *result.get(key, [])]))
    for key in ("added", "duplicates", "discovered", "recovered"):
        result[key] += prior.get(key, 0)
    items = {item["url"]: item for item in [*prior["items"], *result["items"]]}
    result["items"] = list(items.values())
    result["accepted"] = len(items) if job["preview"] else len(result["article_ids"])
    if state == "failed":
        result["outcome"] = "partial"
        return "done"
    return state
