"""Start Pi in an isolated task workspace. It loads a Skill on each invocation."""

import json
import os
import subprocess
import tempfile
import threading
import time
from contextlib import nullcontext
from pathlib import Path

from . import runtime, usage
from .events import EventStream, Report, ResearchError, SubmissionError, _session, decode, session
from .runtime import ROOT
from .usage import time_budget

__all__ = [
    "Report",
    "ResearchError",
    "SubmissionError",
    "decode",
    "review",
    "run",
    "session",
    "time_budget",
]
WEB_ACCESS = ROOT / "pi-runtime/node_modules/pi-web-access/index.ts"
WEB_TOOLS = (
    "web_search",
    "open_results",
    "read_pages",
    "fetch_content",
    "get_search_content",
    "source_check",
    "codemode",
)


def tool_schema(value):
    """Omit generated schema captions and null defaults, retaining every field and type."""
    if isinstance(value, list):
        return [tool_schema(item) for item in value]
    if isinstance(value, dict):
        return {
            key: tool_schema(item)
            for key, item in value.items()
            if not (key == "title" and isinstance(item, str) or key == "default" and item is None)
        }
    return value


def review(context):
    """An optional independent reading of submitted material, in the active Skill's snapshot."""
    active = _session.get()
    if not active or not active.profile or not active.profile.review_path:
        return None
    return run("review", context, time_budget(), review_only=True)


def run(skill, context, timeout=None, *, review_only=False):
    """Replay a dropped model request once, only before any tool execution or submission."""
    budget = timeout if timeout is not None else time_budget()
    recover = os.getenv("PI_CORRECTIONS", "1") != "0"
    if _session.get() and timeout is None and recover:
        budget -= min(40, budget / 4)
    started = time.monotonic()
    try:
        return _invoke(skill, context, budget, review_only)
    except ResearchError as exc:
        remaining = budget - (time.monotonic() - started)
        if not recover or str(exc) != "provider_error" or exc.trace or remaining < 1:
            raise
    result = _invoke(skill, context, remaining, review_only)
    result.elapsed_ms = round((time.monotonic() - started) * 1000)
    return result


def _invoke(skill, context, budget, review_only):
    started = time.monotonic()
    remaining = usage.remaining()
    if remaining == 0:
        raise ResearchError("token_budget_exhausted")
    cli = ROOT / "pi-runtime/node_modules/@earendil-works/pi-coding-agent/dist/bundle/cli.js"
    if not cli.exists() or not WEB_ACCESS.exists():
        raise ResearchError("install_pi_runtime")
    active = _session.get()
    with nullcontext(active.folder) if active else tempfile.TemporaryDirectory() as folder:
        work = Path(folder)
        if active and active.profile:
            profile = active.profile
        else:
            profile = runtime.profile(work, skill)
            if active:
                active.profile = profile
        env = dict(profile.env)
        if remaining is not None:
            env["SUPPLY_TOKEN_BUDGET"] = str(remaining)
        if review_only:
            env.pop("SUPPLY_SKILL_FEEDBACK", None)
        elif active and active.pages:
            prior = work / "read-urls.json"
            prior.write_text(json.dumps(list(active.pages)), encoding="utf8")
            env["SUPPLY_READ_URLS"] = str(prior)
        env["SUPPLY_DEADLINE_MS"] = str(round((time.time() + budget) * 1000))
        tools = () if review_only else WEB_TOOLS
        if schema := context.get("response_schema"):
            env["SUPPLY_RESULT_SCHEMA"] = json.dumps(
                tool_schema(schema), ensure_ascii=False, separators=(",", ":")
            )
            if progress := context.get("response_keys"):
                env["SUPPLY_RESULT_KEYS"] = json.dumps(progress, ensure_ascii=False)
            tools = (*tools, "submit_result")
            context = {
                key: value
                for key, value in context.items()
                if key not in ("response_schema", "response_keys")
            }
        if not review_only:
            context = runtime.task_inputs(work, env, context, profile.library)
            if "SUPPLY_RESOURCES" in env:
                tools = (*tools, "read_context")
        cmd = [
            "node",
            str(cli),
            "--mode",
            "json",
            *(["--session-id", "research"] if active and not review_only else ["--no-session"]),
            "--no-mcp",
            *([] if review_only else ["--extension", str(WEB_ACCESS)]),
            "--extension",
            str(ROOT / ".pi/extensions/research.ts"),
            "--no-context-files",
            "--no-prompt-templates",
            "--skill",
            str(profile.review_path if review_only else profile.skill_path),
            "--tools",
            ",".join(tools),
            "--provider",
            "supply",
            "--model",
            profile.model,
            "--system-prompt",
            profile.review_system if review_only else profile.system,
        ]
        prompt = f"/skill:{skill} " + json.dumps(
            context, ensure_ascii=False, default=str, separators=(",", ":")
        )
        if active and not review_only and "correction" in context:
            feedback = context["correction"]
            feedback = {**feedback, "read_urls": list(active.pages)}
            prompt = json.dumps(feedback, ensure_ascii=False)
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
            stream = EventStream(skill)
            try:
                proc.stdin.write(prompt.encode())
                proc.stdin.close()
                for line in proc.stdout:
                    # Streaming deltas duplicate complete page/results events. Only
                    # parse final tool and message events.
                    if line.startswith(
                        (
                            b'{"type":"message_update"',
                            b'{"type":"tool_execution_update"',
                            b'{"type":"agent_end"',
                            b'{"type":"turn_end"',
                        )
                    ):
                        continue
                    stream.consume(line, round((time.monotonic() - started) * 1000))
                proc.wait()
            finally:
                timer.cancel()
                if proc.poll() is None:
                    proc.kill()
            if usage.remaining() == 0 and not stream.report.submissions and not stream.answer:
                raise ResearchError("token_budget_exhausted", stream.report.calls)
            report = stream.finish(round((time.monotonic() - started) * 1000), partial=expired.is_set())
            if proc.returncode and not expired.is_set():
                if not report.submissions:
                    raise ResearchError("pi_exit", report.calls)
                report.interrupted = True
            report.skill_revision = profile.revision
            return report
