"""Ask Pi for editorial decisions against the pages already read by the collector."""

from datetime import date
from typing import Literal

from pydantic import AwareDatetime, BaseModel, Field, ValidationError, model_validator

from . import pi


class Decision(BaseModel):
    index: int
    action: Literal["include", "exclude", "recheck"]
    reason: str
    published_at: AwareDatetime | None = Field(
        description="仅确知时刻和时区时提交 ISO 8601 时间，否则明确填 null"
    )
    published_on: date | None = Field(description="仅能核实日期时提交 YYYY-MM-DD，否则明确填 null")
    publication_note: str | None = None
    title: str | None = None
    source_name: str | None = None
    summary: str | None = None
    body: str | None = None
    category_id: str | None = None
    publish: bool | None = None

    @model_validator(mode="after")
    def precision(self):
        if self.published_on and self.published_at:
            raise ValueError("only_one_publication_time")
        return self


class Review(BaseModel):
    decisions: list[Decision]
    more: bool = Field(description="还有未调查的相关线索或栏目")
    continuation: str = ""


def assess(context, report, raw):
    candidates = []
    for index, item in enumerate(report.items):
        text = raw.pages.get(item.url, "")
        if len(text) > 12000:
            text = text[:9500] + "\n[…]\n" + text[-2400:]
        candidates.append({"index": index, "draft": item.model_dump(mode="json"), "source_text": text})
    request = {
        **{k: v for k, v in context.items() if k not in ("feed", "response_schema")},
        "candidates": candidates,
        "collector_note": report.reason,
        "response_schema": Review.model_json_schema(mode="serialization"),
    }
    # Fresh context: a second reading of the sources, without the collector's conversation.
    return pi.run("news-editor", request)


def review(context, report, raw):
    if not report.items:
        return
    error = "editorial_decision_missing"
    decisions = {}
    try:
        receipt = assess(context, report, raw)
        raw.calls.extend(receipt.calls)
        raw.pages.update(receipt.pages)
        raw.model_wait_ms += receipt.model_wait_ms
        raw.elapsed_ms += receipt.elapsed_ms
        raw.startup_ms += receipt.startup_ms
        report.more |= bool(receipt.payload.get("more") or receipt.interrupted)
        report.continuation = receipt.payload.get("continuation") or ""
        rows = receipt.payload.get("decisions")
        for row in rows if isinstance(rows, list) else []:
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
                patch = choice.model_dump(exclude={"index", "action", "reason"}, exclude_none=True)
                # Publication precision is the editor's, even if the draft had a clock time.
                times = choice.model_dump(mode="json")
                patch.update(
                    published_at=times["published_at"],
                    published_on=times["published_on"],
                    publication_note=choice.publication_note or choice.reason,
                )
                if "category_id" in choice.model_fields_set:
                    patch["category_id"] = choice.category_id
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
