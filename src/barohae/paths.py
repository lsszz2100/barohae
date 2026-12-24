"""Where Barohae keeps its own files."""

from __future__ import annotations

import os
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
