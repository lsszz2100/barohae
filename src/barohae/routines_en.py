"""How people talk about routines in English."""

from __future__ import annotations

import re

_LEAD = r"(?:(?:please|now|okay|ok|hey|can you|could you|i want you to|from now on)[\s,]+)*"
_SAVE_VERB = r"(?:save|register|remember|store|add|set up|create|make)"
_MINE = r"(?:(?:a|an|my|the|new)\s+)*"
_THIS = r"(?:this|that|it|what (?:we|you|i) just did|the last (?:task|thing|one)|the thing you just did)"
# "save this as my morning routine", "save opening my mail as a routine called mail"
_AS = re.compile(
    rf"^{_LEAD}{_SAVE_VERB}\s+(?P<task>.+?)\s+(?:as|to be|into)\s+{_MINE}(?:(?P<before>[^:]{{1,28}}?)\s+)?routine"
    r"(?:\s+(?:called|named)\s+(?P<after>[^:]{1,28}?))?(?:[\s,]+please)?[.!]*$",
    re.I | re.S,
)
# "create a routine called morning: open my mail"
_CALLED = re.compile(
    rf"^{_LEAD}{_SAVE_VERB}\s+{_MINE}(?:(?P<before>[^:]{{1,28}}?)\s+)?routine(?:\s+(?:called|named)\s+(?P<after>[^:]{{1,28}}?))?"
    r"\s*(?::|\s(?:that|which|to)\s)\s*(?P<task>.+)$",
    re.I | re.S,
)
_LIST = re.compile(
    rf"^{_LEAD}(?:(?:list|show|tell)(?: me)?\s+(?:all\s+)?(?:(?:my|the|saved)\s+)*routines"
    r"|(?:what|which)\s+(?:saved\s+)?routines\s+(?:do i have|are there|have i saved|are saved))[.?!]*$",
    re.I,
)
_DROP = re.compile(rf"^{_LEAD}(?:delete|remove|forget|drop|erase)\s+{_MINE}(?P<name>.*?)\s*routine(?:\s+(?:called|named)\s+(?P<after>.+?))?[.!]*$", re.I)
_RUN = re.compile(
    rf"^{_LEAD}(?:run|start|do|play|execute|begin|perform|go through)\s+{_MINE}(?P<name>.*?)\s*routine"
    r"(?:\s+(?:called|named)\s+(?P<after>.+?))?(?P<more>(?:[\s,]+(?:again|now|please|for me|once more))*)[.!]*$",
    re.I,
)
_JUST_DONE = re.compile(rf"^{_THIS}$", re.I)


def read(text: str) -> tuple[str, str, str] | None:
    """What is wanted ("save", "list", "drop" or "run"), the routine's name and its task. An empty task: the last request."""
    if not re.search(r"\broutines?\b", text, re.I):
        return None
    if _LIST.match(text):
        return "list", "", ""
    for kind, pattern in (("save", _AS), ("save", _CALLED), ("drop", _DROP), ("run", _RUN)):
        if m := pattern.match(text):
            found = m.groupdict()
            name = (found.get("after") or found.get("before") or found.get("name") or "").strip(" '\"")
            task = (found.get("task") or "").strip()
            return kind, name, "" if _JUST_DONE.match(task) else task
    return None
