"""One bounded Pi session per research request. Each caller supplies a typed output adapter."""

import os
import time
from datetime import UTC, datetime

from . import pi


def connected(raw):
    return bool(raw.pages) or any(
        c["tool"] in ("web_search", "source_check") and not c.get("error") for c in raw.calls
    )


def unavailable(raw):
    # A throttled page or an individual provider cannot diagnose a whole
    # multi-region session. Only report a global quota issue for a total outage.
    code = "research_unavailable"
    if not connected(raw) and any(c.get("error_code") == "search_rate_limited" for c in raw.calls):
        code = "search_rate_limited"
    reason = raw.payload.get("reason")
    return pi.ResearchError(code, raw.calls, detail=reason if isinstance(reason, str) else None)


def _bind(response, request, bind, feed_items):
    for url, entry in (feed_items or {}).items():
        response.record(url, entry["text"])
    if not connected(response):
        raise unavailable(response)
    try:
        return bind(response, request), response
    except ValueError as exc:
        error = pi.SubmissionError("invalid_research_fields", response.calls)
        if hasattr(exc, "errors"):
            error.fields = exc.errors(include_input=False, include_context=False, include_url=False)
        raise error from exc


def collect(skill, schema, bind, context, *, feed_items=None, repair=None, review=None):
    """Ask Pi to fix delivery errors in place, never infer replacements in Python."""
    request = {
        **context,
        "as_of": datetime.now(UTC).isoformat(),
        "response_schema": schema.model_json_schema(mode="serialization"),
    }
    start = time.monotonic()
    deadline = start + pi.time_budget()
    corrections = os.getenv("PI_CORRECTIONS", "1") != "0"

    def correct(diagnostics, *, keys=None):
        remaining = deadline - time.monotonic()
        if remaining < 1:
            raise pi.ResearchError("agent_timeout")
        retry = {**request, "correction": diagnostics}
        if keys:
            retry["response_keys"] = {**retry["response_keys"], "expected": keys}
        return _bind(pi.run(skill, retry, remaining), retry, bind, feed_items)

    with pi.session() as active:
        if feed_items:
            active.pages.update(
                {url: entry["text"] for url, entry in feed_items.items() if entry.get("text")}
            )
        try:
            result, raw = _bind(pi.run(skill, request), request, bind, feed_items)
        except pi.ResearchError as exc:
            # A provider can drop the connection between a tool call and the
            # next turn. Resume the session, including failed URL receipts, so
            # Pi can still choose another tool within the same overall budget.
            resume = str(exc) in {"agent_timeout", "provider_error", "pi_exit"} and bool(
                active.pages or exc.trace
            )
            if not corrections or not (resume or exc.repairable):
                raise
            try:
                result, raw = correct(
                    {
                        "validation_error": str(exc),
                        "fields": getattr(exc, "fields", []),
                    }
                )
            except pi.ResearchError as error:
                error.trace = exc.trace + error.trace
                raise
            raw.calls = exc.trace + raw.calls
            raw.elapsed_ms = round((time.monotonic() - start) * 1000)
        else:
            if repair and corrections and deadline - time.monotonic() >= 1:
                repair(result, raw, correct)
        if review:
            result = review(result, raw, context)
        raw.elapsed_ms = max(raw.elapsed_ms, round((time.monotonic() - start) * 1000))
        return result, raw
