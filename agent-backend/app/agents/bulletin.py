"""Bind Pi's editorial choices to their source receipts, retaining complete siblings."""

from datetime import date
from typing import Literal

from pydantic import AwareDatetime, BaseModel, Field, HttpUrl, TypeAdapter

from app.storage.db import Text

from . import news_editor, news_images, pi, research

SKILL = "industry-news"


class Dispatch(BaseModel):
    delivery: Literal["final", "draft"] = "final"
    title: Text
    source_name: Text
    source_role: str | None = None
    url: str
    # Drafts carry the publisher's original notation. The editor resolves precision
    # and timezone before the article reaches the API or the database.
    published_at: str | None = None
    published_on: str | None = None
    publication_note: str | None = None
    repair_index: int | None = None
    category_id: str | None = None
    tags: list[str] = []
    summary: str = Field(min_length=1)
    body: str = Field(min_length=1)
    evidence: str = Field(
        min_length=1,
        max_length=2000,
    )
    image_urls: list[str] = []
    image_state: news_images.ImageState | None = None
    image_page_url: str | None = None
    theme: str | None = None
    image_note: str | None = None
    alt: str = "资讯配图"
    publish: bool


class SourcedDispatch(Dispatch):
    evidence: str | None
    source_note: str | None = None


class Resolution(BaseModel):
    url: Text
    reason: Text


class Submission(Dispatch):
    delivery: Literal["final", "draft"]


class Bulletin(BaseModel):
    items: list[Submission]
    resolved: list[Resolution] = Field(
        default_factory=list,
    )
    reason: str = ""
    continuation: str = ""
    request_followup: bool = False
    more: bool
    status: Literal["ok", "unavailable"] = "ok"


class SourcedBulletin(BaseModel):
    items: list[SourcedDispatch]
    reason: str = ""
    omitted: list[dict] = []
    discovered: int = 0
    recovered: int = 0
    unresolved: list[dict] = []
    more: bool = False
    repair_error: str | None = None
    excluded: list[dict] = []
    duplicate_articles: list[dict] = []
    publication_review: list[dict] = []
    resolved: list[Resolution] = []
    continuation: str = ""
    request_followup: bool = False


def bind_news(payload, response, context):
    """Retain article URLs read by the agent. Never label a paraphrase as a quotation."""
    result = SourcedBulletin(items=[], reason=payload.get("reason") or "")
    if isinstance(payload.get("continuation"), str):
        result.continuation = payload["continuation"]
    if not isinstance(payload.get("items"), list):
        raise pi.SubmissionError("invalid_research_fields", response.calls)
    pending = {r["url"] for r in context.get("unresolved", []) if isinstance(r.get("url"), str)}
    pending.update(r["url"] for r in context.get("correction", {}).get("issues", []) if r.get("url"))
    if isinstance(payload.get("resolved"), list):
        for row in payload["resolved"]:
            try:
                resolved = Resolution.model_validate(row)
            except ValueError:
                continue
            if resolved.url in pending:
                result.resolved.append(resolved)
    result.discovered = len(payload["items"])
    # A non-empty continuation is an explicit cursor. Keep it even if the
    # final checkpoint omitted the flag. Never restart at a newer window.
    result.more = bool(payload.get("more") or result.continuation.strip() or response.interrupted)
    result.request_followup = payload.get("request_followup") is True
    for index, entry in enumerate(payload["items"]):
        try:
            item = Dispatch.model_validate(entry)
            TypeAdapter(HttpUrl).validate_python(item.url)
            if item.delivery == "final":
                if item.published_at is not None and item.published_on is not None:
                    raise ValueError("only_one_publication_time")
                if item.published_at is not None:
                    item.published_at = (
                        TypeAdapter(AwareDatetime).validate_python(item.published_at).isoformat()
                    )
                if item.published_on is not None:
                    item.published_on = date.fromisoformat(item.published_on).isoformat()
            if context.get("kind") == "rss" and item.url not in context["feed"]:
                raise pi.SubmissionError("outside_feed", response.calls)
            if not response.pages.get(item.url):
                response.verify(item.url, item.evidence)
            saved = SourcedDispatch.model_validate(item.model_dump())
            if not response.contains(item.url, item.evidence):
                saved.source_note, saved.evidence = item.evidence, None
            result.items.append(saved)
        except (ValueError, pi.ResearchError) as exc:
            details = {
                "index": index,
                "reason": str(exc) if isinstance(exc, pi.ResearchError) else "invalid_research_fields",
            }
            if hasattr(exc, "errors"):
                details["fields"] = [
                    {"field": ".".join(map(str, err["loc"])), "error": err["type"]}
                    for err in exc.errors(include_input=False, include_context=False, include_url=False)
                ]
            result.omitted.append(details)
            row = entry if isinstance(entry, dict) else {}
            result.unresolved.append({**details, "url": row.get("url"), "title": row.get("title")})
    return result


def prepare_news(context, report, raw, feed):
    """Deliver Pi's final submissions and dispatch only drafts for the requested review."""
    catalog = news_images.catalog(report.items, feed, raw)
    drafts = [item for item in report.items if item.delivery == "draft"]
    if drafts:
        review = report.model_copy(
            update={"items": drafts, "omitted": [], "unresolved": [], "excluded": []}
        )
        news_editor.review(context, review, raw, catalog)
        by_url = {item.url: item for item in review.items}
        report.items = [
            item if item.delivery == "final" else by_url[item.url]
            for item in report.items
            if item.delivery == "final" or item.url in by_url
        ]
        report.more = review.more
        report.continuation = review.continuation
        report.repair_error = review.repair_error
        report.omitted.extend(review.omitted)
        report.unresolved.extend(review.unresolved)
        report.excluded.extend(review.excluded)
    return catalog


def repair_news(report, raw, correct):
    """Only Pi can substitute a different source. Never discard a valid sibling."""
    # A progress cursor is not a submission error. Preserve Pi's decision
    # whether to follow it immediately, without spending another correction turn.
    if not report.unresolved:
        return
    progress = {"issues": report.unresolved}
    if report.more:
        progress.update(continuation=report.continuation, submitted=[item.url for item in report.items])
    try:
        fixes, receipt = correct(progress)
    except pi.ResearchError as exc:
        raw.calls.extend(exc.trace)
        report.repair_error = str(exc)
        return
    if receipt is not raw:
        raw.include(receipt)
    if report.more or fixes.more:
        report.more = fixes.more
        report.request_followup = fixes.request_followup
        report.continuation = (fixes.continuation or report.continuation) if fixes.more else ""
        report.reason = fixes.reason or report.reason
    report.resolved.extend(fixes.resolved)
    pending = {row["index"]: row for row in report.unresolved}
    resolved = {row.url for row in fixes.resolved}
    for key, row in list(pending.items()):
        if row.get("url") in resolved:
            pending.pop(key)
    known = {item.url for item in report.items}
    for item in fixes.items:
        index = item.repair_index
        if index is None:
            index = next((i for i, row in pending.items() if row["url"] == item.url), None)
        if item.url in known:
            # A repair_index can refer to an already verified canonical item.
            # Only Pi may declare these links equivalent.
            if index in pending:
                pending.pop(index)
                report.recovered += 1
            continue
        if index not in pending:
            if "submitted" in progress and item.repair_index is None:
                report.discovered += 1
                report.items.append(item)
                known.add(item.url)
            continue
        report.items.append(item)
        known.add(item.url)
        pending.pop(index)
        report.recovered += 1
    report.unresolved = list(pending.values())
    report.omitted = [row for row in report.omitted if row["index"] in pending]
    if "submitted" in progress:
        outstanding = known | {row.get("url") for row in report.unresolved if row.get("url")}
        for row in fixes.unresolved:
            if row.get("url") in outstanding:
                continue
            if row.get("url"):
                outstanding.add(row["url"])
            issue = {**row, "index": report.discovered}
            report.discovered += 1
            report.omitted.append(issue)
            report.unresolved.append(issue)
    if report.unresolved and fixes.reason:
        report.reason = fixes.reason


def bind(response, context):
    payload = response.payload
    if response.submissions:
        payload = {
            **payload,
            "items": response.records("items", "url"),
            "resolved": response.records("resolved", "url"),
        }
        # A progress-only submission may omit the last cursor. A final clear is authoritative.
        if payload.get("more") and "continuation" not in payload:
            for part in reversed(response.submissions[:-1]):
                if "continuation" in part or part.get("more") is False:
                    payload["continuation"] = part.get("continuation") or ""
                    break
    if payload.get("status") == "unavailable":
        if not payload.get("items"):
            raise research.unavailable(response)
        response.interrupted = True
    return bind_news(payload, response, context)


def collect(context, feed_items=None):
    return research.collect(
        SKILL,
        Bulletin,
        bind,
        context,
        feed_items=feed_items,
        repair=repair_news,
        review=news_editor.check_publication,
    )
