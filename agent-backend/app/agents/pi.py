"""Pi owns all research turns. Consume its official JSONL events and tool receipts."""

import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from contextlib import contextmanager, nullcontext
from contextvars import ContextVar
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import getproxies

from dotenv import dotenv_values, load_dotenv

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")
MODEL_KEYS = ("MODEL", "API_KEY", "BASE_URL")
if not any(os.getenv(k) or os.getenv("PI_" + k) for k in MODEL_KEYS):
    fallback = dotenv_values(ROOT.parent / ".env", interpolate=False)
    if all(fallback.get(k) for k in MODEL_KEYS):
        os.environ.update({k: fallback[k] for k in MODEL_KEYS})
SKILLS = ROOT / ".pi" / "skills"
WEB_ACCESS = ROOT / "pi-runtime/node_modules/pi-web-access/index.ts"
WEB_TOOLS = ("web_search", "fetch_content", "get_search_content", "source_check", "codemode")


class ResearchError(Exception):
    def __init__(self, code, trace=None):
        super().__init__(code)
        self.trace = trace or []


@dataclass
class Report:
    payload: dict
    calls: list = field(default_factory=list)
    pages: dict = field(default_factory=dict)
    elapsed_ms: int = 0
    startup_ms: int = 0
    model_wait_ms: int = 0
    interrupted: bool = False

    def record(self, url, text):
        # Raw HTML, readable text and paged reads can differ for the same URL.
        current = self.pages.get(url, "")
        if text and text not in current:
            self.pages[url] = current + "\n" + text if current else text

    def contains(self, url, excerpt):
        raw = self.pages.get(url, "")
        return bool(excerpt.strip()) and " ".join(excerpt.split()) in " ".join(raw.split())

    def verify(self, url, excerpt):
        if not self.contains(url, excerpt):
            error = ResearchError("original_evidence_missing", self.calls)
            error.fields = [{"url": url, "excerpt": excerpt, "page_read": bool(self.pages.get(url))}]
            raise error


@dataclass
class Session:
    folder: str
    pages: dict = field(default_factory=dict)


_session = ContextVar("pi_task", default=None)


@contextmanager
def session():
    """One Pi conversation and source cache per job, including any correction."""
    with tempfile.TemporaryDirectory() as folder:
        token = _session.set(Session(folder))
        try:
            yield
        finally:
            _session.reset(token)


def time_budget():
    return max(1, int(os.getenv("PI_TIMEOUT", "180")))


def web_proxy():
    """Match the desktop's existing local HTTPS connection for the plugin only."""
    explicit = os.getenv("PI_WEB_PROXY")
    if explicit is not None:
        return explicit if explicit != "direct" else None
    if os.name == "nt" and shutil.which("curl"):
        proxy = getproxies().get("https", "")
        parsed = urlsplit(proxy)
        if (
            parsed.scheme in ("http", "https")
            and parsed.hostname in ("127.0.0.1", "localhost", "::1")
            and not parsed.username
            and not parsed.password
        ):
            return proxy
    return None


def environment(work, *, market=False):
    prefix = "PI_" if any(os.getenv("PI_" + k) for k in MODEL_KEYS) else ""
    model, key, url = (os.getenv(prefix + k) for k in MODEL_KEYS)
    if not all([model, key, url]):
        raise ResearchError("missing_model_configuration")
    env = {
        k: v
        for k, v in os.environ.items()
        if k.upper()
        in {
            "PATH",
            "SYSTEMROOT",
            "WINDIR",
            "TEMP",
            "TMP",
            "PATHEXT",
            "LANG",
            "COMSPEC",
            "HTTPS_PROXY",
            "HTTP_PROXY",
            "NO_PROXY",
            "NODE_EXTRA_CA_CERTS",
        }
    }
    env.update(
        PI_CODING_AGENT_DIR=str(work),
        SUPPLY_MODEL_KEY=key,
        HOME=str(work),
        USERPROFILE=str(work),
        PI_WEB_ACCESS_CACHE_ROOT=str(work),
        PI_WEB_ACCESS_RETRIEVAL_ONLY="1",
        NODE_USE_ENV_PROXY="1",
    )
    for name in (
        "EXA_API_KEY",
        "KEENABLE_API_KEY",
        "BRAVE_API_KEY",
        "TAVILY_API_KEY",
        "SEARXNG_BASE_URL",
    ):
        if os.getenv(name):
            env[name] = os.environ[name]
    provider = {
        "baseUrl": url,
        "api": os.getenv("PI_API", "openai-completions"),
        "apiKey": "$SUPPLY_MODEL_KEY",
        "authHeader": True,
        "models": [{"id": model}],
    }
    (work / "models.json").write_text(json.dumps({"providers": {"supply": provider}}), encoding="utf8")
    config = json.loads((ROOT / ".pi/web-search.json").read_text(encoding="utf8"))
    if proxy := web_proxy():
        config.update(proxy=proxy, lockProxy=True)
    # Only public product research opts in by default. Keep feed and FX URLs local.
    if os.getenv("PI_REMOTE_READER", "1" if market else "0") == "1":
        config["fetchRouting"] = {"providers": ["http", "jina"], "allowRemoteHostedProviders": True}
    providers = config["searchRouting"]["providers"]
    configured = {"BRAVE_API_KEY": "brave", "TAVILY_API_KEY": "tavily", "SEARXNG_BASE_URL": "searxng"}
    providers[:0] = [name for key, name in configured.items() if env.get(key) and name not in providers]
    # A separate, explicitly supplied API key can enable the plugin's native
    # OpenAI web search. Never forward the inference key to a search provider.
    if search_key := os.getenv("PI_OPENAI_SEARCH_API_KEY"):
        env["OPENAI_API_KEY"] = search_key
        env.pop("PI_WEB_ACCESS_RETRIEVAL_ONLY")
        config.update(retrievalOnly=False, openaiSearchProviders=[])
        if search_model := os.getenv("PI_OPENAI_SEARCH_MODEL"):
            config["openaiSearchModel"] = search_model
        if "openai" not in providers:
            providers.insert(0, "openai")
    (work / "web-search.json").write_text(json.dumps(config), encoding="utf8")
    return model, env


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
            if k in ("url", "urls", "query", "queries", "provider", "mode", "model", "markets")
        },
        "duration_ms": event.get("durationMs"),
        "error": bool(event.get("isError") or result.get("isError")),
    }
    if event.get("parentToolCallId"):
        call["nested"] = True
    if tool == "web_search":
        queries = data.get("queries", [])
        call["providers"] = [q["provider"] for q in queries if q.get("provider")]
        call["result_count"] = sum(len(q.get("results") or []) for q in queries)
        call["error"] |= not any(not q.get("error") for q in queries)
    elif tool == "fetch_content":
        requested = set(args.get("urls") or [args.get("url")])
        received = []
        for page in data.get("urls", []):
            url = page.get("url")
            if url in requested and not page.get("error") and page.get("content"):
                report.record(url, (page.get("title") or "") + "\n" + page["content"])
                received.append(url)
        call["read_urls"] = received
        call["error"] |= not received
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
        if url and not call["error"] and not details.get("error") and details.get("contentLength"):
            for item in result.get("content", []):
                if item.get("type") == "text":
                    # Exclude plugin metadata (page title, pagination and deadline text).
                    _, _, body = item["text"].partition("\n\n")
                    report.record(url, body.split("\n\n---\nShowing chars ", 1)[0])
            if url in report.pages:
                call["read_urls"] = [url]
    if call["error"]:
        # Record only a technical code, never provider messages or credentials.
        errors = [q.get("error") for q in data.get("queries", [])]
        errors.extend(p.get("error") for p in data.get("urls", []))
        errors.append((result.get("details") or {}).get("error"))
        if any(re.search(r"\b429\b|rate[ _-]?limit|quota", str(e), re.IGNORECASE) for e in errors):
            call["error_code"] = "search_rate_limited"
    report.calls.append(call)


def merge_submission(previous, current):
    """Keep earlier articles/regions when Pi submits in batches."""
    if previous and isinstance(previous.get("items"), list) and isinstance(current.get("items"), list):
        items = {}
        for i, row in enumerate([*previous["items"], *current["items"]]):
            url = row.get("url") if isinstance(row, dict) else None
            items[url if isinstance(url, str) and url else i] = row
        merged = {**current, "items": list(items.values())}
        if previous.get("resolved"):
            merged["resolved"] = [*previous["resolved"], *(current.get("resolved") or [])]
        return merged
    if not previous or previous.get("sku") != current.get("sku"):
        return current
    before, after = previous.get("regions"), current.get("regions")
    if not isinstance(before, list) or not isinstance(after, list):
        return current
    updated = {r["region_id"] for r in after}
    return {**current, "regions": [r for r in before if r["region_id"] not in updated] + after}


def decode(data, elapsed, timestamps=None, *, partial=False):
    args = {}
    report = Report({}, elapsed_ms=elapsed)
    if active := _session.get():
        report.pages = active.pages
    answer = ""
    submitted = None
    turn = None
    error_code = None
    for i, line in enumerate(data.splitlines()):
        if not line.strip():
            continue
        try:
            event = json.loads(line)
        except ValueError:
            if partial:
                break
            raise ResearchError("invalid_agent_response", report.calls) from None
        kind = event["type"]
        if timestamps:
            if kind == "agent_start":
                report.startup_ms = timestamps[i]
            elif kind == "turn_start":
                turn = timestamps[i]
            elif kind == "message_end" and event["message"]["role"] == "assistant" and turn is not None:
                report.model_wait_ms += timestamps[i] - turn
                turn = None
        if kind == "tool_execution_start":
            args[event["toolCallId"]] = event.get("args", {})
        elif kind == "tool_execution_end":
            params = args.pop(event["toolCallId"], {})
            if event["toolName"] == "submit_result":
                if not event.get("isError") and (event["result"].get("details") or {}).get("submitted"):
                    submitted = merge_submission(submitted, params)
            else:
                receipt(report, event, params)
        elif kind == "message_end" and event["message"]["role"] == "assistant":
            if event["message"].get("stopReason") == "error":
                error = event["message"].get("errorMessage", "").lower()
                code = "rate_limited" if "429" in error or "rate limit" in error else "provider_error"
                error_code = code
                continue
            error_code = None
            answer = "".join(c["text"] for c in event["message"]["content"] if c["type"] == "text")
    if submitted is not None:
        report.interrupted = partial or bool(error_code)
        report.payload = submitted
        return report
    if partial:
        raise ResearchError("agent_timeout", report.calls)
    if error_code:
        raise ResearchError(error_code, report.calls)
    try:
        content = json.loads(re.sub(r"^```(?:json)?\s*|\s*```$", "", answer.strip()))
        if not isinstance(content, dict):
            raise ResearchError("invalid_agent_response", report.calls)
        report.payload = content
    except ValueError:
        raise ResearchError("invalid_agent_response", report.calls) from None
    return report


def run(skill, context, timeout=None):
    started = time.monotonic()
    cli = ROOT / "pi-runtime/node_modules/@earendil-works/pi-coding-agent/dist/bundle/cli.js"
    if not cli.exists() or not WEB_ACCESS.exists():
        raise ResearchError("install_pi_runtime")
    active = _session.get()
    with nullcontext(active.folder) if active else tempfile.TemporaryDirectory() as folder:
        work = Path(folder)
        model, env = environment(work, market=skill == "gpu-reference-price")
        budget = timeout if timeout is not None else time_budget()
        env["SUPPLY_DEADLINE_MS"] = str(round((time.time() + budget) * 1000))
        search = (SKILLS / "search/SKILL.md").read_text(encoding="utf8")
        system = f"{search}\n仅执行当前任务。"
        tools = WEB_TOOLS
        library = SKILLS / skill / "references/routes.json"
        if library.is_file():
            env["SUPPLY_SOURCE_LIBRARY"] = str(library)
            tools = (*tools, "open_sources")
        if regions := context.get("regions"):
            env["SUPPLY_REGIONS"] = json.dumps([row["region_id"] for row in regions])
        if schema := context.get("response_schema"):
            if skill == "industry-news":
                env["SUPPLY_NEWS"] = "1"
            env["SUPPLY_RESULT_SCHEMA"] = json.dumps(schema, ensure_ascii=False)
            tools = (*tools, "submit_result")
            context = {k: v for k, v in context.items() if k != "response_schema"}
            system += "\n用 submit_result 提交已完成的结果。若需要更正，重新调用 submit_result。"
        cmd = [
            "node",
            str(cli),
            "--mode",
            "json",
            *(["--session-id", "research"] if active else ["--no-session"]),
            "--no-mcp",
            "--extension",
            str(WEB_ACCESS),
            "--extension",
            str(ROOT / ".pi/extensions/research.ts"),
            "--no-context-files",
            "--no-prompt-templates",
            "--skill",
            str(SKILLS / skill / "SKILL.md"),
            "--tools",
            ",".join(tools),
            "--provider",
            "supply",
            "--model",
            model,
            "--system-prompt",
            system,
        ]
        prompt = f"/skill:{skill} " + json.dumps(context, ensure_ascii=False, default=str)
        if active and "correction" in context:
            prompt = json.dumps(context["correction"], ensure_ascii=False)
        # Timestamp the actual JSONL stream. Neither the provider's stderr nor raw
        # model reasoning is persisted in job results.
        with subprocess.Popen(
            cmd,
            cwd=folder,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        ) as proc:
            expired = threading.Event()

            def abort():
                expired.set()
                proc.kill()

            timer = threading.Timer(budget, abort)
            timer.start()
            data = bytearray()
            timestamps = []
            try:
                proc.stdin.write(prompt.encode())
                proc.stdin.close()
                for line in proc.stdout:
                    # Streaming deltas duplicate complete page/results events. Only
                    # keep the lifecycle events consumed by decode().
                    if line.startswith(
                        (
                            b'{"type":"message_update"',
                            b'{"type":"tool_execution_update"',
                            b'{"type":"agent_end"',
                            b'{"type":"turn_end"',
                        )
                    ):
                        continue
                    if len(data) + len(line) > 32 * 1024 * 1024:
                        raise ResearchError("agent_response_too_large")
                    timestamps.append(round((time.monotonic() - started) * 1000))
                    data.extend(line)
                proc.wait()
            finally:
                timer.cancel()
                if proc.poll() is None:
                    proc.kill()
            report = decode(
                data, round((time.monotonic() - started) * 1000), timestamps, partial=expired.is_set()
            )
            if proc.returncode and not expired.is_set():
                if skill != "industry-news" or not report.payload.get("items"):
                    raise ResearchError("pi_exit", report.calls)
                report.interrupted = True
            return report
