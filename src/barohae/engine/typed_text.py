"""Typed text never reaches a file or a log: only its length and a kind."""

from __future__ import annotations

import re
import sys
import threading
from collections import OrderedDict
from typing import Any, TextIO

MAX_VALUES = 512
MIN_VALUE_CHARS = 3
WORD_ONLY_BELOW = 6
KINDS = ("text", "payment", "credential", "password", "card number")

_lock = threading.Lock()
_values: OrderedDict[str, str] = OrderedDict()
_pattern: re.Pattern[str] | None = None

_QUOTES = {'"': '"', "'": "'", "“": "”", "”": "”", "‘": "’", "’": "’", "`": "`"}
_TYPE_LINE = re.compile(r"""\b(type|write)(\s*#\s*\d+)?(?:\s+|\s*:\s*)(["'“”‘’`])([^\r\n]*)""", re.I)
_TYPE_BARE = re.compile(
    r"""(?:^|(?<=: )|(?<=  ))([\s>*`-]*)(type|write)(\s*#\s*\d+)?(?:\s*:\s*|\s+)(?![\[#"'“”‘’`])([^\r\n]+)""", re.M
)
_PLACEHOLDER = re.compile(r"\[typed \d+ chars?: [a-z ]+\]")


def kind_of(value: str, hint: str = "text") -> str:
    """The kind a placeholder names: a card number by its shape, else `hint`."""
    digits = re.sub(r"[\s-]", "", value)
    if 13 <= len(digits) <= 19 and digits.isdigit() and _luhn(digits):
        return "card number"
    return hint if hint in KINDS else "text"


def _luhn(digits: str) -> bool:
    total = 0
    for i, ch in enumerate(reversed(digits)):
        d = int(ch)
        if i % 2:
            d = d * 2 - 9 if d > 4 else d * 2
        total += d
    return total % 10 == 0


def placeholder(value: str, kind: str | None = None) -> str:
    """`[typed 12 chars: text]`: what is kept of a typed value."""
    n = len(value)
    return f"[typed {n} char{'' if n == 1 else 's'}: {kind or _known_kind(value)}]"


def _known_kind(value: str) -> str:
    with _lock:
        hint = _values.get(value, "text")
    return kind_of(value, hint)


def remember(value: Any, kind: str = "text") -> None:
    """Scrub `value` from everything written from now on."""
    global _pattern
    if not isinstance(value, str) or not value:
        return
    kind = kind if kind in KINDS else "text"
    with _lock:
        old = _values.pop(value, None)
        if old is not None and KINDS.index(old) > KINDS.index(kind):
            kind = old
        _values[value] = kind
        while len(_values) > MAX_VALUES:
            _values.popitem(last=False)
        _pattern = None


def forget_all() -> None:
    """Drop every remembered value (tests)."""
    global _pattern
    with _lock:
        _values.clear()
        _pattern = None


def _value_pattern() -> re.Pattern[str] | None:
    global _pattern
    with _lock:
        if _pattern is None:
            parts = []
            for v in sorted((v for v in _values if len(v) >= MIN_VALUE_CHARS), key=len, reverse=True):
                e = re.escape(v)
                parts.append(rf"(?<!\w){e}(?!\w)" if len(v) < WORD_ONLY_BELOW else e)
            _pattern = re.compile("|".join(parts)) if parts else re.compile(r"(?!)")
        return _pattern


def _line(m: re.Match[str]) -> str:
    verb, el, quote, body = m.group(1), m.group(2) or "", m.group(3), m.group(4)
    end = body.rfind(_QUOTES.get(quote, quote))
    value, tail = (body[:end], body[end + 1 :]) if end >= 0 else (body, "")
    if _PLACEHOLDER.fullmatch(value.strip()):
        return m.group(0)
    return f"{verb}{el} {placeholder(value)}{tail}"


def scrub(text: Any) -> Any:
    """`text` with every typed value replaced by its placeholder."""
    if not isinstance(text, str) or not text:
        return text
    out = _TYPE_LINE.sub(_line, text)
    out = _TYPE_BARE.sub(lambda m: f"{m.group(1)}{m.group(2)}{m.group(3) or ''} {placeholder(m.group(4))}", out)
    pattern = _value_pattern()
    if pattern is not None and pattern.pattern != "(?!)":
        out = pattern.sub(lambda m: placeholder(m.group(0)), out)
    return out


class ScrubbedStream:
    """A text stream that scrubs what is written to it, then passes it on."""

    def __init__(self, inner: TextIO):
        self._inner = inner

    def write(self, s: str) -> int:
        self._inner.write(scrub(s))
        return len(s)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)


def scrub_console() -> None:
    for name in ("stdout", "stderr"):
        stream = getattr(sys, name)
        if stream is not None and not isinstance(stream, ScrubbedStream):
            setattr(sys, name, ScrubbedStream(stream))


def scrub_obj(obj: Any, keep: frozenset[str] = frozenset()) -> Any:
    """`scrub` on every string in nested dicts, lists and tuples."""
    if isinstance(obj, str):
        return scrub(obj)
    if isinstance(obj, dict):
        return {k: (v if k in keep else scrub_obj(v)) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [scrub_obj(v) for v in obj]
    return obj
