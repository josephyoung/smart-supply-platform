"""Pass Pi the original page excerpts and keep its independent review receipt."""

from typing import Literal

from bs4 import BeautifulSoup
from pydantic import BaseModel

from app.storage.db import Text

from . import pi


class Decision(BaseModel):
    region_id: str
    placement: Literal["quote", "sample", "candidate"]
    source_role: Text
    reason: Text
    request_followup: bool


class Review(BaseModel):
    decisions: list[Decision]


def source_text(page, *excerpts):
    """Preserve the original title, quoted text and metadata even on long product pages."""
    raw = " ".join(page.split())
    structured = ""
    if "<html" in raw.lower():
        page = BeautifulSoup(raw, "html.parser")
        # A static document can show a loading placeholder while carrying its
        # complete offer in JSON-LD. Preserve the original data for Pi to read.
        structured = "\n".join(
            node.get_text(strip=True) for node in page.select('script[type="application/ld+json"]')
        )
        for node in page.select("[hidden], [style]"):
            if node.attrs and (
                "hidden" in node.attrs
                or any(
                    style.split("!")[0] in ("display:none", "visibility:hidden")
                    for style in "".join(node.get("style", "").lower().split()).split(";")
                )
            ):
                node.decompose()
        visible = " ".join(page.get_text(" ", strip=True).split())
    else:
        visible = raw
    parts = [visible[:2200]]
    if structured:
        parts.append("JSON-LD\n" + structured[:4200])
    for excerpt in excerpts:
        if not excerpt:
            continue
        needle = " ".join(excerpt.split())
        if any(needle in part for part in parts):
            continue
        for section in (visible, raw):
            if (pos := section.find(needle)) >= 0:
                parts.append(section[max(0, pos - 650) : pos + len(needle) + 650])
                break
    return " […] ".join(parts)


def decide(submitted, raw, context):
    """Return only decisions and IDs received from the review Skill."""
    if not submitted:
        return {}
    expected = [row["region_id"] for row in submitted]
    try:
        receipt = pi.review(
            {
                "product": context.get("product"),
                "task_instruction": context.get("task_instruction"),
                "records": submitted,
                "response_schema": Review.model_json_schema(mode="serialization"),
            }
        )
    except pi.ResearchError as exc:
        # Keep the draft as evidence. The worker never promotes unreviewed drafts.
        raw.calls.extend(exc.trace)
        raw.review = {"error": str(exc), "pending": expected}
        return {}
    if receipt is None:
        raw.review = {"error": "review_unavailable", "pending": expected}
        return {}
    raw.include(receipt)
    decisions = {}
    for record in receipt.records("decisions", "region_id"):
        try:
            choice = Decision.model_validate(record)
        except ValueError:
            continue
        if choice.region_id in expected:
            decisions[choice.region_id] = choice
    raw.review = {
        "decisions": [choice.model_dump() for choice in decisions.values()],
        "elapsed_ms": receipt.elapsed_ms,
    }
    if pending := [key for key in expected if key not in decisions]:
        raw.review["pending"] = pending
    return decisions
