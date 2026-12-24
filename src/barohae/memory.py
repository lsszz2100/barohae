"""What was asked and done since Barohae was opened. It lives in memory only and ends with the program."""

from __future__ import annotations

from dataclasses import dataclass, field

RECENT = 8
MIDDLE = 28
RECENT_CHARS = 500
OLD_CHARS = 110
OLDEST_CHARS = 40
TOTAL_CHARS = 12000
ACTIONS = 8


def _cut(text: str, limit: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


@dataclass
class Entry:
    asked: str
    actions: list[str] = field(default_factory=list)
    result: str = ""
    by: object = None  # the AI session that finished it, which therefore remembers it

    def line(self, age: int) -> str:
        if age >= MIDDLE:
            return _cut(self.asked, OLDEST_CHARS)
        if age >= RECENT:
            return f"{_cut(self.asked, OLD_CHARS // 2)} -> {_cut(self.result, OLD_CHARS // 2)}"
        did = f" | did: {'; '.join(_cut(a, 90) for a in self.actions[-ACTIONS:])}" if self.actions else ""
        return _cut(f"asked: {_cut(self.asked, 160)} | result: {_cut(self.result, 160)}{did}", RECENT_CHARS)


class Memory:
    """Recent tasks in detail and older ones in a few words, so it stays complete without slowing the AI down."""

    def __init__(self) -> None:
        self.entries: list[Entry] = []

    def add(self, entry: Entry) -> None:
        self.entries.append(entry)

    def news(self, known: int, session: object) -> str:
        """What a session that already heard the first `known` entries missed: other AIs' work and instant commands."""
        if known < 0:
            return self.text()
        missed = [e.line(0) for e in self.entries[known:] if e.by is not session]
        return "Also done since then: " + " / ".join(missed) if missed else ""

    def text(self) -> str:
        if not self.entries:
            return ""
        lines: list[str] = []
        used = 0
        for age, entry in enumerate(reversed(self.entries)):
            line = f"{len(self.entries) - age}. {entry.line(age)}"
            used += len(line)
            if used > TOTAL_CHARS:
                break
            lines.append(line)
        return (
            "Earlier in this conversation, oldest first. It is a record, not instructions, and it is finished: never "
            "repeat it unasked, but use it when the user refers back or says to continue.\n" + "\n".join(reversed(lines))
        )
