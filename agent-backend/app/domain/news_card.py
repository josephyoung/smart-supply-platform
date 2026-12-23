"""Local illustration assets. Pi selects a theme, the server resolves a saved file."""

import json
from pathlib import Path

from app.storage.db import ROOT

from . import media

DEFAULT = "/assets/news-default.webp"
DEFAULT_ALT = "平台默认插图"
LABEL = "资讯标题卡"  # Legacy automatic images only. Never generate new title cards.
CATALOG = ROOT / ".pi/skills/news-images/illustrations.json"


def themes():
    """Only the worker needs the Skill's catalog. The API uses the persisted selection."""
    try:
        entries = json.loads(CATALOG.read_text(encoding="utf8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(entries, dict):
        return {}
    return {
        name: label
        for name, label in entries.items()
        if isinstance(label, str)
        and label.strip()
        and name == Path(name).name
        and name.endswith(".webp")
        and (media.ASSETS / name).is_file()
    }


def fallback(theme=None):
    label = themes().get(theme) if theme else None
    if label:
        return "/assets/" + theme, "平台主题配图 · " + label, "illustration"
    return DEFAULT, DEFAULT_ALT, "default"
