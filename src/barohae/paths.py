"""Where Barohae keeps its own files."""

from __future__ import annotations

import os
import secrets
from pathlib import Path


def data_dir() -> Path:
    base = os.environ.get("BAROHAE_DATA_DIR") or os.path.join(
        os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "Barohae"
    )
    path = Path(base)
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    return path


def work_dir() -> Path:
    """An empty folder for the AI programs, so they never start inside a project."""
    path = data_dir() / "work"
    path.mkdir(exist_ok=True)
    return path


def local_key() -> str:
    """Known only to this Windows account, so that nobody else on this PC can give the widget orders."""
    path = data_dir() / "local.key"
    try:
        if len(key := path.read_text(encoding="ascii").strip()) >= 32:
            return key
    except (OSError, ValueError):
        pass
    key = secrets.token_urlsafe(32)
    path.write_text(key, encoding="ascii")
    return key
