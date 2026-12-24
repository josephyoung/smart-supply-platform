"""Build an isolated Pi profile from operator credentials and the active Skill."""

import hashlib
import json
import os
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import getproxies

from dotenv import dotenv_values, load_dotenv

from .events import ResearchError

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")
MODEL_KEYS = ("MODEL", "API_KEY", "BASE_URL")
if not any(os.getenv(k) or os.getenv("PI_" + k) for k in MODEL_KEYS):
    fallback = dotenv_values(ROOT.parent / ".env", interpolate=False)
    if all(fallback.get(k) for k in MODEL_KEYS):
        os.environ.update({k: fallback[k] for k in MODEL_KEYS})
SKILLS = ROOT / ".pi" / "skills"
# Credential forwarding is confined to this list. A Skill cannot request other secrets.
REQUIRED = {
    "brave": "BRAVE_API_KEY",
    "tavily": "TAVILY_API_KEY",
    "searxng": "SEARXNG_BASE_URL",
    "bocha": "BOCHA_API_KEY",
    "baizhi": "BAIZHI_API_KEY",
    "zai": "ZAI_API_KEY",
    "openai": "OPENAI_API_KEY",
}
OPTIONAL = (
    "PARALLEL_API_KEY",
    "EXA_API_KEY",
    "KEENABLE_API_KEY",
    "JINA_API_KEY",
    "DEGOOG_API_KEY",
    "FIRECRAWL_API_KEY",
    "CRAWL4AI_BASE_URL",
    "CRAWL4AI_API_TOKEN",
)


def web_settings(skill, env):
    """Read routing for each task. No implicit provider ranking or model-key reuse."""
    base = ROOT / ".pi/web-search.json"
    paths = [base, SKILLS / "search/web-search.json"]
    if skill and (profile := SKILLS / skill / "web-search.json").is_file():
        paths.append(profile)
    config = {}
    try:
        for path in paths:
            config.update(json.loads(path.read_text(encoding="utf8")))
        remote = config.pop("remoteFetchRouting")
        if os.getenv("PI_REMOTE_READER") == "1":
            if not config["fetchRouting"].get("allowRemoteHostedProviders"):
                config["fetchRouting"] = remote
        elif "PI_REMOTE_READER" in os.environ:
            config["fetchRouting"] = {"providers": ["http"], "allowRemoteHostedProviders": False}
        if proxy := web_proxy():
            config.update(proxy=proxy, lockProxy=True)
        for name in (*OPTIONAL, *REQUIRED.values()):
            source = "PI_OPENAI_SEARCH_API_KEY" if name == "OPENAI_API_KEY" else name
            if value := os.getenv(source):
                env[name] = value

        def available(providers):
            if not isinstance(providers, list):
                raise TypeError
            return [
                name
                for name in dict.fromkeys(providers)
                if name not in REQUIRED or REQUIRED[name] in env
            ]

        routing = config["searchRouting"]
        routing["providers"] = available(routing["providers"])
        selected = config.get("searchProvider", "auto")
        chosen = available(selected if isinstance(selected, list) else [selected])
        if not chosen or not routing["providers"]:
            raise ResearchError("no_search_provider")
        if selected == "auto":
            # pi-web-access uses searchRouting only when no default provider key
            # is present. Even a literal "auto" would bypass the configured route.
            config.pop("searchProvider", None)
        elif isinstance(selected, list):
            config["searchProvider"] = chosen
            env["SUPPLY_WEB_PROVIDERS"] = json.dumps(chosen)
        if "OPENAI_API_KEY" in env:
            env.pop("PI_WEB_ACCESS_RETRIEVAL_ONLY", None)
            config.update(retrievalOnly=False, openaiSearchProviders=[])
            if name := os.getenv("PI_OPENAI_SEARCH_MODEL"):
                config["openaiSearchModel"] = name
        return config
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise ResearchError("invalid_search_configuration") from exc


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


def environment(work, *, skill=None):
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
    provider = {
        "baseUrl": url,
        "api": os.getenv("PI_API", "openai-completions"),
        "apiKey": "$SUPPLY_MODEL_KEY",
        "authHeader": True,
        "models": [{"id": model}],
    }
    (work / "models.json").write_text(json.dumps({"providers": {"supply": provider}}), encoding="utf8")
    config = web_settings(skill, env)
    (work / "web-search.json").write_text(json.dumps(config), encoding="utf8")
    return model, env


@dataclass(frozen=True)
class Profile:
    model: str
    system: str
    skill_path: Path
    revision: str
    env: dict = field(repr=False)
    review_path: Path | None = None
    review_system: str = ""
    library: dict = field(default_factory=dict, repr=False)


class Attachment(list):
    """An optional task dataset. Only a pointer goes to the model until it reads it."""


def task_inputs(work, env, context, library):
    """Expose only the current session's named data through a read-only tool."""
    files = dict(library)

    def visit(item, path):
        if isinstance(item, Attachment) and item:
            files[path] = item
            return {"resource": path, "count": len(item)}
        if isinstance(item, dict):
            return {k: visit(v, f"{path}.{k}" if path else k) for k, v in item.items()}
        if isinstance(item, list):
            return [visit(v, f"{path}.{i}") for i, v in enumerate(item)]
        return item

    request = visit(context, "")
    if library:
        request["library"] = {k: len(v) for k, v in library.items()}
    if files:
        path = work / "resources.json"
        path.write_text(json.dumps(files, ensure_ascii=False, default=str), encoding="utf8")
        env["SUPPLY_RESOURCES"] = str(path)
    return request


def link_references(markdown, refs=None):
    """Give Pi clickable references to a Skill's Markdown links, without fetching them."""
    if refs is None:
        refs = {}

    def name(match):
        label, url = match.groups()
        ref = refs.setdefault(url, f"s{len(refs) + 1}")
        return f"[{ref}] {label} ({urlsplit(url).netloc})"

    text = re.sub(r"(?<!!)\[([^\]\n]+)\]\((https?://[^\s()]+)\)", name, markdown)
    return text, {ref: url for url, ref in refs.items()}


def profile(work, skill):
    """Snapshot the same Skill and routing for all turns of this one session."""
    src = SKILLS / skill / "SKILL.md"
    common = SKILLS / "search" / "SKILL.md"
    if not src.is_file() or not common.is_file():
        raise ResearchError("skill_not_found")
    model, env = environment(work, skill=skill)
    task = work / "instructions" / skill / "SKILL.md"
    task.parent.mkdir(parents=True, exist_ok=True)
    # Skill-maintained source notes are plain Markdown, read afresh for each job.
    # Sharing the same reference namespace lets Pi combine them with web hits.
    notes = sorted((src.parent / "references").glob("*.md"))
    parts = {path.name: path.read_text(encoding="utf8") for path in [src, *notes]}
    refs_by_url, library, inline = {}, {}, []
    for name, content in parts.items():
        text, links = link_references(content, refs_by_url)
        if text.startswith("<!-- on-demand -->"):
            rows = []
            heading = ""
            for line in text.splitlines()[1:]:
                if line.startswith("#"):
                    heading = line.lstrip("# ")
                elif line.strip():
                    rows.append({"section": heading, "text": line.strip()})
            library[name] = rows
        else:
            inline.append(text)
    task.write_text("\n\n".join(inline), encoding="utf8")
    # Shared only with the extension inside this task, including a resumed turn.
    cache = work / "page-refs.json"
    cache.write_text(json.dumps(links), encoding="utf8")
    env["SUPPLY_PAGE_REFS"] = str(cache)
    system = common.read_text(encoding="utf8")
    submit = common.with_name("submission.md")
    review_system = submit.read_text(encoding="utf8") if submit.is_file() else system
    receipt = src.with_name("on-submit.md")
    feedback = receipt.read_text(encoding="utf8").strip() if receipt.is_file() else ""
    if feedback:
        env["SUPPLY_SKILL_FEEDBACK"] = feedback
    revision = hashlib.sha256()
    review_path = None
    review = src.parent / "review" / "SKILL.md"
    if review.is_file():
        review_path = task.parent / "review" / "SKILL.md"
        review_path.parent.mkdir()
        review_path.write_bytes(review.read_bytes())
        revision.update(review_path.read_bytes())
    for part in (
        system.encode(),
        review_system.encode(),
        json.dumps(parts, ensure_ascii=False).encode(),
        feedback.encode(),
        (work / "web-search.json").read_bytes(),
    ):
        revision.update(part)
    return Profile(
        model, system, task, revision.hexdigest()[:16], env, review_path, review_system, library
    )
