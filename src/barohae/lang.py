"""The language of the menus and messages. What the user says may be in any language."""

from __future__ import annotations

import ctypes
import sys

LANGUAGES = ("ko", "en")
KOREAN = 0x12  # Windows' primary language number
_now = "ko"


def of_windows() -> str:
    if sys.platform != "win32":
        return "en"
    return "ko" if ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0x3FF == KOREAN else "en"


def use(language: str) -> None:
    global _now
    _now = language if language in LANGUAGES else "en"


def t(korean: str, english: str) -> str:
    return korean if _now == "ko" else english
