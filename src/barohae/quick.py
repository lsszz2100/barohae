"""What a quick command does. `instant` recognises the Korean ones and `instant_en` the English ones."""

from __future__ import annotations

from dataclasses import dataclass

NEW_TAB = "https://www.google.com/"


@dataclass(frozen=True)
class Instant:
    reply: str
    url: str = ""
    browser: str | None = None  # exe name; None: the browser in front, else the default one
    app: str = ""
    keys: str = ""
