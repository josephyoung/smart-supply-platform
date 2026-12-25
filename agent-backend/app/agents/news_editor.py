"""Ask Pi for editorial decisions against the pages already read by the collector."""

from datetime import date
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ValidationError, model_validator

from . import news_images, pi, source_review


class Publication(BaseModel):
    index: int
    action: Literal["include", "duplicate", "exclude", "recheck"]
    duplicate_of: int | None = None
    reason: str


class PublicationReview(BaseModel):
    decisions: list[Publication]


def publication_request(items, pages, context):
    """A small, independent comparison of the whole delivery, including earlier checkpoints."""
    candidates = []
    for index, item in enumerate(items):
        page = pages.get(item.url, "")
        candidates.append(
            {
                "index": index,
                "url": item.url,
                "title": item.title,
                "publisher": item.source_name,
                "role": item.source_role,
                "date": item.published_at or item.published_on,
                "summary": item.summary,
                "source_excerpt": source_review.source_text(page)[:900],
                "evidence": (item.evidence or "")[:450],
            }
        )
    submitted = {item.url for item in items}
    known = [row for row in context.get("known_articles", []) if row["url"] not in submitted]
    return {
        "source": context.get("source"),
        "instruction": context.get("instruction"),
        "task_instruction": context.get("task_instruction"),
        "candidates": candidates,
        "known": [
            {
                "index": i,
                "title": row["title"],
                "date": row.get("published_at") or row.get("published_on"),
            }
            for i, row in enumerate(known, len(items))
        ],
        "response_schema": PublicationReview.model_json_schema(),
    }, known


def check_publication(report, raw, context):
    """Apply Pi's explicit source and same-event decisions, never classify by title or domain."""
    if not report.items:
        return report
    request, known = publication_request(report.items, raw.pages, context)
    error = "editorial_decision_missing"
    choices = {}
    try:
        receipt = pi.review(request)
        if receipt is None:  # No review Skill configured for this session.
            return report
        raw.include(receipt)
        for row in receipt.records("decisions", "index"):
            try:
                choice = Publication.model_validate(row, strict=True)
            except ValidationError:
                continue
            if 0 <= choice.index < len(report.items):
                choices[choice.index] = choice
    except pi.ResearchError as exc:
        raw.calls.extend(exc.trace)
        report.repair_error = error = str(exc)

    references = {i: row["url"] for i, row in enumerate(known, len(report.items))}
    references.update(
        {i: report.items[i].url for i, choice in choices.items() if choice.action == "include"}
    )
    retained = []
    for index, item in enumerate(report.items):
        choice = choices.get(index)
        detail = {"title": item.title, "url": item.url, "reason": choice.reason if choice else error}
        if choice:
            report.publication_review.append({**detail, "action": choice.action})
            if choice.action == "include":
                retained.append(item)
                continue
            if choice.action == "exclude":
                report.excluded.append(detail)
                continue
            if choice.action == "duplicate":
                if original := references.get(choice.duplicate_of):
                    report.duplicate_articles.append({**detail, "duplicate_of": original})
                    continue
                detail["reason"] = "missing_duplicate_reference"
        issue = {"index": index, **detail}
        report.omitted.append(issue)
        report.unresolved.append(issue)
    report.items = retained
    return report


class Decision(BaseModel):
    index: int
    action: Literal["include", "exclude", "recheck"]
    reason: str
    published_at: AwareDatetime | None
    published_on: date | None
    publication_note: str | None = None
    title: str | None = None
    source_name: str | None = None
    summary: str | None = None
    body: str | None = None
    category_id: str | None = None
    publish: bool | None = None
    image_indexes: list[int] | None = None
    theme: str | None = None
    alt: str | None = None

    @model_validator(mode="after")
    def precision(self):
        if self.published_on and self.published_at:
            raise ValueError("only_one_publication_time")
        return self


class Review(BaseModel):
    decisions: list[Decision]
    more: bool
    continuation: str = ""


def assess(context, report, raw, catalog):
    candidates = []
    for index, item in enumerate(report.items):
        text = raw.pages.get(item.url, "")
        if len(text) > 6500:
            source = text
            text = source_review.source_text(source, item.evidence)
            if "<html" not in source.lower() and source[-850:] not in text:
                text += "\n[…]\n" + source[-850:]
        candidates.append(
            {
                "index": index,
                "draft": item.model_dump(mode="json", exclude_none=True),
                "source_text": text,
                "publication_metadata": catalog.dates.get(item.url, []),
                "image_candidates": news_images.candidates(catalog.images.get(item.url, [])),
            }
        )
    request = {
        **{k: v for k, v in context.items() if k not in ("feed", "response_schema")},
        "candidates": candidates,
        "collector_note": report.reason,
        "response_schema": Review.model_json_schema(mode="serialization"),
    }
    # Fresh context: a second reading of the sources, without the collector's conversation.
    return pi.run("news-editor", request)


def review(context, report, raw, catalog):
    if not report.items:
        return
    error = "editorial_decision_missing"
    decisions = {}
    try:
        receipt = assess(context, report, raw, catalog)
        raw.calls.extend(receipt.calls)
        for url, text in receipt.pages.items():
            raw.record(url, text)
        raw.model_wait_ms += receipt.model_wait_ms
        raw.elapsed_ms += receipt.elapsed_ms
        raw.startup_ms += receipt.startup_ms
        report.more |= bool(
            receipt.payload.get("more") or receipt.payload.get("continuation") or receipt.interrupted
        )
        report.continuation = receipt.payload.get("continuation") or report.continuation
        rows = receipt.records("decisions", "index")
        for row in rows:
            if not isinstance(row, dict):
                continue
            # Pi can also return a JSON patch without a tool call. Omission in a
            # patch means unchanged. Explicit nulls mean the date is unknown.
            times = {"published_at": None, "published_on": None}
            index = row.get("index")
            if (
                row.get("action") == "include"
                and times.keys().isdisjoint(row)
                and isinstance(index, int)
                and 0 <= index < len(report.items)
            ):
                draft = report.items[index]
                times.update(published_at=draft.published_at, published_on=draft.published_on)
            # Optional image metadata must never discard an otherwise usable article.
            if "image_indexes" in row:
                selections = row.get("image_indexes")
                row = {
                    **row,
                    "image_indexes": [v for v in selections if type(v) is int]
                    if isinstance(selections, list)
                    else [],
                }
            try:
                choice = Decision.model_validate({**times, **row})
            except ValidationError:
                continue
            decisions[choice.index] = choice
    except pi.ResearchError as exc:
        raw.calls.extend(exc.trace)
        error = str(exc)
        report.repair_error = error
    accepted = []
    for index, item in enumerate(report.items):
        choice = decisions.get(index)
        code = error
        if choice:
            if choice.action == "include":
                patch = choice.model_dump(
                    exclude={"index", "action", "reason", "image_indexes"}, exclude_none=True
                )
                if choice.image_indexes is not None:
                    options = catalog.images.get(item.url, [])
                    patch["image_urls"] = news_images.selected(options, choice.image_indexes)
                    patch["image_note"] = choice.reason
                    catalog.editor_checked.add(item.url)
                # Publication precision is the editor's, even if the draft had a clock time.
                times = choice.model_dump(mode="json")
                patch.update(
                    published_at=times["published_at"],
                    published_on=times["published_on"],
                    publication_note=choice.publication_note or choice.reason,
                )
                for field in ("category_id", "theme"):
                    if field in choice.model_fields_set:
                        patch[field] = getattr(choice, field)
                try:
                    accepted.append(type(item).model_validate({**item.model_dump(), **patch}))
                    continue
                except ValidationError:
                    code = "invalid_editorial_fields"
            elif choice.action == "exclude":
                report.excluded.append({"url": item.url, "title": item.title, "reason": choice.reason})
                continue
            else:
                code = choice.reason
        issue = {"index": index, "reason": code, "url": item.url, "title": item.title}
        report.omitted.append(issue)
        report.unresolved.append(issue)
    report.items = accepted
