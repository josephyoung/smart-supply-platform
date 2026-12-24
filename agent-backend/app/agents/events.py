"""Pi JSONL transport. Only actual reads count as page receipts."""

import json
import re
import tempfile
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from . import usage

if TYPE_CHECKING:
    from .runtime import Profile


class ResearchError(Exception):
    repairable = False

    def __init__(self, code, trace=None, *, detail=None):
        super().__init__(code)
        self.trace = trace or []
        self.detail = detail
        active = _session.get()
        self.skill_revision = active.profile.revision if active and active.profile else None


class SubmissionError(ResearchError):
    """Correctable contract mismatch. Only the agent can resubmit the record."""

    repairable = True


@dataclass
class Report:
    payload: dict
    calls: list = field(default_factory=list)
    pages: dict = field(default_factory=dict)
    elapsed_ms: int = 0
    startup_ms: int = 0
    model_wait_ms: int = 0
    interrupted: bool = False
    submissions: list[dict] = field(default_factory=list)
    skill_revision: str = ""
    review: dict = field(default_factory=dict)

    def records(self, collection, key, *, patch=False, **scope):
        """Combine incremental tool submissions by the key of a transport contract."""
        rows = {}
        for part in self.submissions or [self.payload]:
            if any(part.get(k) != v for k, v in scope.items()):
                continue
            entries = part.get(collection)
            if not isinstance(entries, list):
                continue
            seen = set()
            for value in entries:
                identity = value.get(key) if isinstance(value, dict) else None
                # Preserve malformed/ambiguous rows for the contract to report.
                if not isinstance(identity, (str, int)) or identity in seen:
                    identity = object()
                seen.add(identity)
                # An optional field omitted in an incremental patch stays intact.
                # An explicit null clears it. Nested records are replaced as units.
                rows[identity] = {**rows[identity], **value} if patch and identity in rows else value
        return list(rows.values())

    def include(self, other):
        self.calls.extend(other.calls)
        if self.pages is not other.pages:
            for url, text in other.pages.items():
                self.record(url, text)
        self.elapsed_ms += other.elapsed_ms
        self.startup_ms += other.startup_ms
        self.model_wait_ms += other.model_wait_ms
        self.interrupted |= other.interrupted
        self.skill_revision = other.skill_revision or self.skill_revision

    def record(self, url, text):
        # Raw HTML, readable text and paged reads can differ for the same URL.
        current = self.pages.get(url, "")
        if text and text not in current:
            self.pages[url] = current + "\n" + text if current else text

    def unread_urls(self):
        """Failed batch members that have not since been read by another tool."""
        return list(
            dict.fromkeys(
                url
                for call in self.calls
                for url in call.get("failed_urls", [])
                if url not in self.pages
            )
        )

    def contains(self, url, excerpt):
        raw = self.pages.get(url, "")
        return bool(excerpt.strip()) and " ".join(excerpt.split()) in " ".join(raw.split())

    def verify(self, url, excerpt):
        if not self.contains(url, excerpt):
            error = SubmissionError("original_evidence_missing", self.calls)
            error.fields = [{"url": url, "excerpt": excerpt, "page_read": bool(self.pages.get(url))}]
            raise error


@dataclass
class Session:
    folder: str
    profile: "Profile | None" = None
    pages: dict = field(default_factory=dict)


_session = ContextVar("pi_task", default=None)


@contextmanager
def session():
    """One Pi conversation and source cache per job, including any correction."""
    with tempfile.TemporaryDirectory() as folder:
        active = Session(folder)
        token = _session.set(active)
        try:
            yield active
        finally:
            _session.reset(token)


def receipt(report, event, args):
    """pi-web-access publishes per-query and per-URL results, even for batch calls."""
    tool = event["toolName"]
    result = event["result"]
    data = result.get("structuredContent") or {}
    call = {
        "tool": tool,
        "arguments": {
            k: v
            for k, v in args.items()
            if k
            in (
                "url",
                "urls",
                "query",
                "queries",
                "domainFilter",
                "provider",
                "mode",
                "model",
                "markets",
                "refs",
            )
        },
        "duration_ms": event.get("durationMs"),
        "error": bool(event.get("isError") or result.get("isError")),
    }
    if event.get("parentToolCallId"):
        call["nested"] = True
    if tool == "web_search":
        queries = data.get("queries", [])
        call["providers"] = [
            name
            for q in queries
            if not q.get("error")
            for name in (q.get("providers") or [q.get("provider")])
            if name
        ]
        missing = data.get("unreturnedProviders")
        if missing:
            call["unreturned_providers"] = missing
        # A batch can also contain successful queries alongside a failed one
        # when the plugin chooses the provider automatically.
        if missing or any(q.get("error") for q in queries):
            codes = set()
            for query in queries:
                diagnostic = str(
                    query.get("error") or (query.get("answer") or "").partition("## Provider errors")[2]
                )
                if re.search(r"\b429\b|rate[ _-]?limit|quota", diagnostic, re.IGNORECASE):
                    codes.add("search_rate_limited")
                elif re.search(r"timeout|timed out", diagnostic, re.IGNORECASE):
                    codes.add("search_timeout")
                elif re.search(r"fetch failed|network|ECONN", diagnostic, re.IGNORECASE):
                    codes.add("network_error")
                elif match := re.search(r"\b(?:HTTP|error)\s+([45]\d\d)\b", diagnostic, re.IGNORECASE):
                    codes.add("http_" + match[1])
            if any(not q.get("error") for q in queries):
                call["partial_error_codes"] = sorted(codes) or ["incomplete_scan"]
        call["result_count"] = sum(len(q.get("results") or []) for q in queries)
        call["truncated"] = bool((result.get("details") or {}).get("truncated"))
        call["error"] |= not any(not q.get("error") for q in queries)
    elif tool == "fetch_content":
        requested = dict.fromkeys(args.get("urls") or [args.get("url")])
        received = []
        for page in data.get("urls", []):
            url = page.get("url")
            status = page.get("status")
            if isinstance(status, int) and not 200 <= status < 300:
                call.setdefault("http_errors", {})[url] = status
                continue
            if url in requested and not page.get("error") and page.get("content"):
                report.record(url, (page.get("title") or "") + "\n" + page["content"])
                received.append(url)
        call["read_urls"] = received
        failed = [url for url in requested if url and url not in received]
        if failed:
            call["failed_urls"] = failed
        call["error"] |= not received
    elif tool == "read_pages":
        # Text extracted from the same raw page may span HTML elements.
        requested = set((result.get("details") or {}).get("urls") or args.get("urls") or [])
        for view in data.get("views", []):
            url = view.get("url")
            if url in requested and url in report.pages and not view.get("error"):
                report.record(url, view.get("text"))
    elif tool == "source_check":
        artifact = (result.get("details") or {}).get("artifact") or {}
        sources = artifact.get("sources", [])
        fetched = {s["url"] for s in sources if s.get("fetched")}
        received = []
        for passage in artifact.get("passages", []):
            url = passage.get("source_url")
            # The same artifact can contain provider summaries and real page spans.
            if url in fetched and passage.get("extraction_span") and passage.get("text"):
                report.record(url, passage["text"])
                received.append(url)
        call["read_urls"] = list(dict.fromkeys(received))
        call["result_count"] = len(sources)
        call["error"] |= not sources and bool(artifact.get("errors"))
    elif tool == "get_search_content":
        # web_search(includeContent) can populate the plugin's page cache directly.
        details = result.get("details") or {}
        url = details.get("url")
        if (
            url
            and not call["error"]
            and not details.get("error")
            and details.get("contentLength")
            and (url in report.pages or not any(url in c.get("http_errors", {}) for c in report.calls))
        ):
            for item in result.get("content", []):
                if item.get("type") == "text":
                    # Exclude plugin metadata (page title, pagination and deadline text).
                    _, _, body = item["text"].partition("\n\n")
                    report.record(url, body.split("\n\n---\nShowing chars ", 1)[0])
            if url in report.pages:
                call["read_urls"] = [url]
    if call["error"] or call.get("failed_urls"):
        # Record only a technical code, never provider messages or credentials.
        errors = [q.get("error") for q in data.get("queries", [])]
        errors.extend(p.get("error") for p in data.get("urls", []))
        errors.extend(call.get("http_errors", {}).values())
        errors.append((result.get("details") or {}).get("error"))
        if any(re.search(r"\b429\b|rate[ _-]?limit|quota", str(e), re.IGNORECASE) for e in errors):
            call["error_code"] = "search_rate_limited"
    report.calls.append(call)


class EventStream:
    """Decode complete Pi events as they arrive. Keep receipts, not duplicate stream deltas."""

    def __init__(self, skill="pi"):
        self.skill = skill
        self.report = Report({})
        if active := _session.get():
            self.report.pages = active.pages
        self.args = {}
        self.answer = ""
        self.turn = None
        self.error_code = None
        self.malformed = False

    def consume(self, line, at=None):
        if not line.strip():
            return
        try:
            self._consume(json.loads(line), at)
        except (ValueError, KeyError, TypeError, AttributeError):
            # A killed process can leave a partial final JSONL line. Never
            # throw away a completed submission because of a later broken line.
            self.malformed = True

    def _consume(self, event, at):
        report = self.report
        kind = event["type"]
        if kind == "agent_start" and at is not None:
            report.startup_ms = at
        elif kind == "turn_start":
            self.turn = at
        elif kind == "tool_execution_start":
            self.args[event["toolCallId"]] = event.get("args") or {}
        elif kind == "tool_execution_end":
            params = self.args.pop(event["toolCallId"], {})
            if event["toolName"] != "submit_result":
                receipt(report, event, params)
                return
            result = event["result"]
            if (
                not event.get("isError")
                and not result.get("isError")
                and (result.get("details") or {}).get("submitted")
                and isinstance(params, dict)
            ):
                # The turn-completion hint belongs to the tool, not the business result.
                report.submissions.append({k: v for k, v in params.items() if k != "final"})
        elif kind == "message_end" and event["message"]["role"] == "assistant":
            message = event["message"]
            usage.record(self.skill, message)
            if self.turn is not None and at is not None:
                report.model_wait_ms += at - self.turn
                self.turn = None
            if message.get("stopReason") in ("error", "aborted"):
                error = (message.get("errorMessage") or "").lower()
                self.error_code = (
                    "rate_limited" if "429" in error or "rate limit" in error else "provider_error"
                )
                return
            self.error_code = None
            self.answer = "".join(c["text"] for c in message["content"] if c["type"] == "text")

    def finish(self, elapsed, *, partial=False):
        report = self.report
        report.elapsed_ms = elapsed
        if report.submissions:
            report.interrupted = partial or self.malformed or bool(self.error_code)
            report.payload = report.submissions[-1]
            return report
        if partial:
            raise ResearchError("agent_timeout", report.calls)
        if self.error_code:
            raise ResearchError(self.error_code, report.calls)
        try:
            content = json.loads(re.sub(r"^```(?:json)?\s*|\s*```$", "", self.answer.strip()))
        except ValueError:
            raise SubmissionError("invalid_agent_response", report.calls) from None
        if self.malformed or not isinstance(content, dict):
            raise SubmissionError("invalid_agent_response", report.calls)
        report.payload = content
        return report


def decode(data, elapsed, timestamps=None, *, partial=False):
    stream = EventStream()
    for i, line in enumerate(data.splitlines()):
        stream.consume(line, timestamps[i] if timestamps else None)
    return stream.finish(elapsed, partial=partial)
