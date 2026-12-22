"""Verify the submitted quotation against the original fixing. No provider selection."""

import re
from collections import defaultdict
from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import AwareDatetime, BaseModel, Field, HttpUrl, TypeAdapter

from . import pi, research

SKILL = "fx-rate"


class Pair(BaseModel):
    base: str = Field(pattern="^[A-Z]{3}$")
    quote: str = Field(pattern="^[A-Z]{3}$")
    units: Decimal = Field(gt=0, default=Decimal(1))
    value: Decimal = Field(gt=0)


class Fixing(BaseModel):
    status: Literal["quoted", "missing", "unavailable"]
    reason: str
    url: str | None = None
    source_day: date | None = None
    published_at: AwareDatetime | None = None
    rates: list[Pair] = []


class Delivery(Fixing):
    # Diagnostics are generated from the actual rows, not supplied by Pi.
    omitted_rates: list[dict] = []


def verify_rate(raw, url, value):
    # A rate may omit trailing zeroes. Do not accept a substring of another quotation.
    number = format(value, "f")
    token = number.rstrip("0").rstrip(".") if "." in number else number
    tail = "0*" if "." in token else r"(?:\.0+)?"
    if not re.search(r"(?<![\d.])" + re.escape(token) + tail + r"(?!\d|\.\d)", raw.pages.get(url, "")):
        error = pi.SubmissionError("original_evidence_missing", raw.calls)
        error.fields = [{"url": url, "value": number, "page_read": bool(raw.pages.get(url))}]
        raise error


def bind(response, context):
    payload = response.payload
    report = Delivery.model_validate({**payload, "rates": [], "omitted_rates": []})
    if report.status == "unavailable":
        raise research.unavailable(response)
    if report.status != "quoted":
        return report
    TypeAdapter(HttpUrl).validate_python(report.url)
    if str(report.source_day) != str(context["day"]):
        raise pi.SubmissionError("source_day_mismatch", response.calls)

    currency = context.get("cross_currency")
    groups = defaultdict(dict)
    rows = payload.get("rates")
    if not isinstance(rows, list):
        raise pi.SubmissionError("invalid_research_fields", response.calls)
    for index, row in enumerate(rows):
        try:
            pair = Pair.model_validate(row)
            sides = {pair.base, pair.quote}
            if len(sides) != 2 or not sides.intersection({"USD", "CNY"}):
                raise ValueError
            key = next(iter(sides - {"USD", "CNY"}), None)
            if currency and key != currency:
                continue
            verify_rate(response, report.url, pair.value)
            signature = (pair.base, pair.quote, pair.units, pair.value)
            groups[key][signature] = pair
        except ValueError:
            report.omitted_rates.append({"index": index, "reason": "invalid_rate"})
        except pi.SubmissionError as exc:
            if key == currency:
                raise
            report.omitted_rates.append({"index": index, "reason": str(exc)})

    if currency not in groups:
        raise pi.SubmissionError(
            "missing_cross_rate" if currency else "missing_usd_cny", response.calls
        )
    for key, equations in groups.items():
        if len(equations) != 1:
            if key == currency:
                raise pi.SubmissionError("ambiguous_pair", response.calls)
            report.omitted_rates.append({"currency": key, "reason": "ambiguous_pair"})
            continue
        report.rates.extend(equations.values())
    return report


def collect(context):
    return research.collect(SKILL, Fixing, bind, context)
