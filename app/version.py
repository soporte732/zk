"""Application version helper backed by the root VERSION file."""

from __future__ import annotations

from app.config import BASE_DIR

VERSION_FILE = BASE_DIR / "VERSION"


def get_version() -> str:
    try:
        return VERSION_FILE.read_text(encoding="utf-8").strip() or "0.0.0"
    except Exception:
        return "0.0.0"
