"""Collection mechanics only. Pi selects, verifies and classifies the stories."""

import hashlib
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from email.utils import parsedate_to_datetime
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


def incremental_window(conn, job, rule, end):
    """Keep the live cursor, with one bounded overlap for late indexing."""
    last = one(
        conn,
        """SELECT result->'window' AS span FROM run
        WHERE kind='news' AND target=%s AND version BETWEEN %s AND %s
        AND prompt_version BETWEEN %s AND %s AND state='done' AND NOT preview
        AND news_backfill_days IS NULL AND news_retry_of IS NULL
        AND result->'window' ? 'since' AND result->'window' ? 'until'
        AND (result->>'outcome' IS DISTINCT FROM 'partial'
             OR coalesce(result->>'accepted','0') <> '0')
        ORDER BY started DESC LIMIT 1""",
        (
            rule["id"],
            rule["scan_version"],
            job["version"],
            rule["prompt_scan_version"],
            job["prompt_version"],
        ),
    )
    midnight = end.replace(hour=0, minute=0, second=0, microsecond=0)
    since = start = midnight
    if last:
        previous = last["span"]
        cutoff = datetime.fromisoformat(previous["until"]).astimezone(BJ)
        period = timedelta(minutes=rule["interval_minutes"])
        # A missed scan across midnight must not drop the previous evening.
        earliest = midnight - min(2 * period, timedelta(days=1))
        if earliest <= cutoff <= end:
            since = cutoff
            # Quick manual refreshes must neither shrink the overlap nor extend
            # it before the first scan of this source and instruction version.
            prior_start = previous.get("overlap_since") or previous["since"]
            start = max(datetime.fromisoformat(prior_start).astimezone(BJ), cutoff - period, earliest)
    return {
        "mode": "incremental",
        "timezone": "Asia/Shanghai",
        "from": start.date().isoformat(),
        "since": since.isoformat(),
        "until": end.isoformat(),
        **({"overlap_since": start.isoformat()} if start < since else {}),
    }


def recent_themes(conn):
    """Give Pi the themes on the current public page, in the same order as the API."""
    return [
        {"url": row["url"], "theme": row["cover"].removeprefix("/assets/")}
        for row in many(
            conn,
            """
            SELECT url,cover,cover_origin FROM article WHERE visible
            ORDER BY coalesce((published_at AT TIME ZONE 'Asia/Shanghai')::date,published_on)
            DESC NULLS LAST,published_at DESC NULLS LAST,id LIMIT 15""",
        )
        if row["cover_origin"] == "illustration"
    ]


def window(conn, job, rule):
    end = job["started"].astimezone(BJ)
    attempt = job.get("result") or {}
    if job.get("news_retry_of") and not attempt.get("window"):
        attempt = one(
            conn,
            "SELECT result FROM run WHERE id=%s AND target=%s AND kind='news'",
            (job["news_retry_of"], rule["id"]),
        )["result"]
    if attempt.get("window"):
        # Only a follow-up of this run or an explicit retry may see old leads.
        span = {**attempt["window"], "mode": "resume"}
    elif days := job.get("news_backfill_days"):
        span = {
            "mode": "backfill",
            "timezone": "Asia/Shanghai",
            "from": (end.date() - timedelta(days=days - 1)).isoformat(),
            "until": end.isoformat(),
        }
    else:
        span = incremental_window(conn, job, rule, end)
    first = date.fromisoformat(span["from"])
    last = datetime.fromisoformat(span["until"])
    known = many(
        conn,
        """SELECT title,url,published_at,published_on FROM article
        WHERE url IS NOT NULL AND (source_id=%s OR visible) AND
        (published_at BETWEEN %s AND %s OR published_on BETWEEN %s AND %s
        OR (published_at IS NULL AND published_on IS NULL AND collected_at >= %s))
        ORDER BY collected_at DESC NULLS LAST,id DESC""",
        (
            rule["id"],
            datetime.combine(first, datetime.min.time(), BJ),
            last,
            first,
            last.date(),
            datetime.combine(first, datetime.min.time(), BJ),
        ),
    )
    return {
        "window": span,
        "known_articles": Attachment(known),
        "recent_themes": recent_themes(conn),
        "unresolved": attempt.get("unresolved") or [],
        "continuation": attempt.get("continuation") or "",
        "excluded": attempt.get("excluded") or [],
    }


def within_window(span, instant=None, day=None):
    """Compare typed dates without filling in a time or guessing a timezone."""
    start = date.fromisoformat(span["from"])
    end = datetime.fromisoformat(span["until"])
    if instant and instant.tzinfo is not None:
        boundary = span.get("overlap_since") or span.get("since")
        since = (
            datetime.fromisoformat(boundary)
            if boundary
            else datetime.combine(start, datetime.min.time(), BJ)
        )
        return since <= instant <= end
    if day:
        return start <= day <= end.astimezone(BJ).date()
    return True


def feed_in_window(span, published):
    """Only skip an RSS/Atom entry with an explicit publication date outside this run."""
    if not published:
        return True
    try:
        day = date.fromisoformat(published)
    except ValueError:
        try:
            instant = datetime.fromisoformat(published)
        except ValueError:
            try:
                instant = parsedate_to_datetime(published)
            except (ValueError, OverflowError, TypeError):
                return True  # Pi sees the unparsed notation.
        return within_window(span, instant=instant)
    return within_window(span, day=day)


def apply_window(report, span):
    """Compare only dates resolved by Pi, never infer one from text or retrieval time."""
    accepted = []
    for item in report.items:
        instant = datetime.fromisoformat(item.published_at) if item.published_at else None
        day = date.fromisoformat(item.published_on) if item.published_on else None
        if within_window(span, instant, day):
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

    def complete_page(url):
        options, issue = resources.publication_images(url)
        catalog.extend(url, options)
        if issue:
            catalog.issues.setdefault(url, []).append(issue)
        else:
            catalog.text_only.discard(url)

    with ThreadPoolExecutor(max_workers=3) as pool:
        for group in batched(pending, 12):
            if job and not renew(job):
                raise pi.ResearchError("lease_lost", raw.calls)
            files.update(pool.map(download, group))
        shared = shared_covers(files)
        for url in shared.intersection(files):
            catalog.issues.setdefault(url, []).append("same_cover_on_different_articles")
        # A readable transcript does not contain all of a publisher's image metadata.
        # Reopen only those incomplete receipts, never every article or a search results page.
        missing = [item for item in pending if not files[item.url]]
        incomplete = {item.url for item in missing if item.url in catalog.text_only}
        if job is not None:
            list(pool.map(complete_page, incomplete))
        themes = Counter(item.theme for item in missing if item.theme)
        for item in missing:
            if item.theme and (
                themes[item.theme] > 1
                or any(
                    prior["theme"] == item.theme and prior["url"] != item.url
                    for prior in catalog.recent_themes
                )
            ):
                catalog.issues.setdefault(item.url, []).append("repeated_theme")
        unresolved = [
            item
            for item in pending
            if item.url in shared
            or (
                not files[item.url]
                and (
                    job is None
                    or item.url in incomplete
                    or item.image_urls
                    or catalog.issues.get(item.url)
                    or item.image_state == "unverified"
                    or (
                        catalog.images.get(item.url)
                        and item.url not in catalog.editor_checked
                        and item.image_state != "absent"
                    )
                )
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
    skipped_by_date = 0
    if rule["kind"] == "rss":
        entries = resources.feed(rule["url"])
        with db() as conn:
            for url, entry in entries.items():
                if not feed_in_window(context["window"], entry.get("published")):
                    skipped_by_date += 1
                    continue
                existing = news.existing(conn, rule["id"], entry["id"], url.split("#", 1)[0])
                # A later feed edition may supply the original after a text-only release.
                if (
                    not existing
                    or (entry["images"] and news.automatic_image(conn, existing))
                    or (entry.get("published") and news.can_enrich_time(existing))
                ):
                    feed[url] = entry
        duplicates = len(entries) - len(feed) - skipped_by_date
    data = {
        "window": context["window"],
        "items": [],
        "duplicates": duplicates,
        "feed_outside_window": skipped_by_date,
        "discovered": duplicates,
        "omitted": [],
        "excluded": [],
        "duplicate_articles": [],
        "publication_review": [],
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
        if data["items"]:
            request["known_articles"] = Attachment([*context.get("known_articles", []), *data["items"]])
        try:
            report, receipt = bulletin.collect(request, local)
            if report.items:
                if not renew(job):
                    raise pi.ResearchError("lease_lost", receipt.calls)
                catalog = bulletin.prepare_news(request, report, receipt, local)
                catalog.recent_themes = context.get("recent_themes", [])
                apply_window(report, context["window"])
        except pi.ResearchError as exc:
            raw.calls.extend(exc.trace)
            raw.skill_revision = exc.skill_revision or raw.skill_revision
            data.update(more=True, reason=str(exc), error_code=str(exc))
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
            data["agent_reason"] = report.reason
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
            item["image_reviewed"] = item["url"] in catalog.reviewed
            item["image_candidates_count"] = len(catalog.images.get(item["url"], []))
            if issues := catalog.issues.get(item["url"]):
                item["image_issues"] = issues
        data["duplicates"] += len(batch["duplicate_articles"])
        for k in (
            "items",
            "unresolved",
            "omitted",
            "excluded",
            "resolved",
            "duplicate_articles",
            "publication_review",
        ):
            data[k].extend(batch[k])
    retain_pending(data, context["unresolved"])
    return data, raw, assets, feed


def retain_pending(data, previous):
    """An unmentioned pending link must survive a partial or empty rescan."""
    accounted = {
        row["url"]
        for field in ("items", "unresolved", "excluded", "resolved", "duplicate_articles")
        for row in data.get(field, [])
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
        upgrade = bool(
            (existing.get("cover_origin") != "illustration" or item.get("image_reviewed"))
            and item.get("theme")
            and item["theme"] in news_card.themes()
        )
        if (files or upgrade) and news.replace_image(
            conn, existing, files, alt=item.get("alt"), use_fallback=upgrade, theme=item.get("theme")
        ):
            existing = news.existing(conn, job["target"], external, link.split("#")[0])
            item["image_origin"] = existing["cover_origin"]
        else:
            item["image_origin"] = "preserved"
        # Keep recording incoming source revisions without replacing the owner's edits.
        cover = existing["cover"]
        alt = existing["alt"] or "资讯配图"
        body_image = news.present(conn, existing, False)["body_image"]
    else:
        pictures = news.save_photos(conn, files, sources=sources)
        if pictures:
            cover, alt, item["image_origin"] = pictures[0], item.get("alt") or "原文配图", "source"
        else:
            cover, alt, item["image_origin"] = news_card.fallback(item.get("theme"))
        body_image = pictures[1] if len(pictures) > 1 else cover
        alternatives = pictures[2:]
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
    return news.insert(
        conn,
        story,
        agent=True,
        alternatives=alternatives,
        sources=sources,
        cover_origin=item["image_origin"],
    )


def search_issue(result):
    """Report transport gaps, never decide whether an article is relevant."""
    searches = [c for c in result.get("calls", []) if c["tool"] == "web_search"]
    if searches and all(
        c.get("error_code") == "search_rate_limited"
        or "search_rate_limited" in c.get("partial_error_codes", [])
        for c in searches
    ):
        return "search_rate_limited"
    if searches and all(c.get("error") or c.get("partial_error_codes") for c in searches):
        return "incomplete_scan"
    if result.get("unread_urls") and not result.get("read_urls"):
        return "incomplete_scan"
    return None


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
    unfinished = bool(result.get("more") or result["omitted"] or result["unresolved"])
    valid = len(result["items"]) if job["preview"] else len(result["article_ids"])
    result["accepted"] = valid
    result["outcome"] = "complete"
    issue = search_issue(result)
    if issue and result.get("error_code") in (None, "research_unavailable"):
        result["error_code"] = issue
        # Keep verified articles. A degraded search must not look identical
        # to a clean, empty scan, nor start a second paid run by itself.
        result["outcome"] = "partial"
    if unfinished:
        result["outcome"] = "partial" if valid else "failed"
        if not valid:
            result["reason"] = (
                result["omitted"][0]["reason"]
                if result["omitted"]
                else result.get("reason") or result.get("repair_error") or "incomplete_scan"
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
        and (
            result.get("request_followup")
            or (
                result.get("error_code") != "search_rate_limited"
                and (state == "failed" or result.get("interrupted"))
            )
        )
    ):
        state = "queued"

    prior = job.get("result") or {}
    if not prior.get("accepted"):
        return state
    # First delivery was committed before requeuing. Merge receipts, not DB writes.
    for key in ("read_urls", "article_ids"):
        result[key] = list(dict.fromkeys([*prior.get(key, []), *result.get(key, [])]))
    for key in ("duplicate_articles", "publication_review"):
        result[key] = [*prior.get(key, []), *result.get(key, [])]
    for key in ("added", "duplicates", "discovered", "recovered", "feed_outside_window"):
        result[key] = result.get(key, 0) + prior.get(key, 0)
    items = {item["url"]: item for item in [*prior["items"], *result["items"]]}
    result["items"] = list(items.values())
    result["accepted"] = len(items) if job["preview"] else len(result["article_ids"])
    if state == "failed":
        result["outcome"] = "partial"
        return "done"
    return state
