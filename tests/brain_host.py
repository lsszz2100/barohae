"""Run the brain's host-dependent parts as on one OS, whatever OS runs the tests."""

from __future__ import annotations

import sys
import types

SYS_PLATFORM = {"macos": "darwin", "windows": "win32", "linux": "linux"}

HOST: str | None = None


def as_brain_host(monkeypatch, platform: str) -> None:
    """Make the brain read key names and its own OS as on `platform`."""
    import barohae.engine.act.keys as keys
    import barohae.engine.brain.prompt as prompt
    import barohae.engine.platforms as platforms

    name = SYS_PLATFORM[platform]
    monkeypatch.setattr(sys.modules[__name__], "HOST", platform)
    own = "windows" if name == "win32" else "macos"
    monkeypatch.setattr(keys, "sys", types.SimpleNamespace(platform=name))
    monkeypatch.setattr(platforms, "local_platform", lambda: own)
    monkeypatch.setattr(prompt, "local_platform", lambda: own)


def pinned() -> bool:
    import barohae.engine.act.keys as keys

    return keys.sys is not sys


def reads_windows_keys() -> bool:
    """Does the brain read key names like a Windows brain right now?"""
    import barohae.engine.act.keys as keys

    return keys.sys.platform == "win32"
