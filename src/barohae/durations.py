"""How long and how often a request asks for something: "30초 이상", "한 시간 반 동안", "열 번 반복"."""

from __future__ import annotations

import re

TASK_S = 30 * 60
MAX_TASK_S = 8 * 3600
UNIT = {"시간": 3600, "분": 60, "초": 1}
_SINO = {c: i for i, c in enumerate("일이삼사오육칠팔구", 1)}
_NATIVE = {
    "한": 1, "두": 2, "세": 3, "네": 4, "다섯": 5, "여섯": 6, "일곱": 7, "여덟": 8, "아홉": 9, "열": 10,
    "스무": 20,
}  # fmt: skip
_NUMBER = rf"\d+(?:\.\d+)?|[일이삼사오육칠팔구십백]+|{'|'.join(_NATIVE)}"
_ONE = rf"(?<![가-힣\d.])({_NUMBER})\s*(시간|분|초)(\s*반)?"
_ONE_MORE = rf"(?:{_NUMBER})\s*(?:분|초)(?:\s*반)?"
# A length of time to keep going, not a delay ("5분 뒤"), an age ("5분 이상 된") or a property ("3분짜리").
_LASTING = re.compile(
    rf"{_ONE}(?:\s*{_ONE_MORE})*\s*(?:정도|쯤)?\s*(?:동안|이상|넘게|내내|간(?!격)|만(?!에)|(?=해|계속|정도|쯤))"
    r"(?!\s*(?:된|지난|걸|남|짜리|뒤|후|전|마다))"
)
_PART = re.compile(rf"({_NUMBER})\s*(시간|분|초)(\s*반)?")
_REPEATING = re.compile(rf"반복|계속|번갈아|(?:{_NUMBER})\s*(?:번|회)(?!째|호)")


_WORDS = {
    "a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
    "ten": 10, "fifteen": 15, "twenty": 20, "thirty": 30, "forty": 40, "forty-five": 45, "fifty": 50, "sixty": 60, "ninety": 90,
    "half an": 0.5, "half a": 0.5,
}  # fmt: skip
_AMOUNT = rf"\d+(?:\.\d+)?|{'|'.join(sorted(_WORDS, key=len, reverse=True))}"
_ENGLISH_PART = rf"({_AMOUNT})\s+(hour|minute|second)s?\b(\s+and a half)?"
_FOR = r"(?:at least|no less than|more than|over|about|around|exactly|another|a full)"
# "for 30 seconds", "at least five minutes", "ten minutes or more"; not "in 5 minutes", "a timer for 5 minutes".
_ENGLISH_LASTING = re.compile(
    rf"(?:(?<!timer )(?<!alarm )(?<!reminder )\b(?:for|wait)\s+(?:{_FOR}\s+)*|\bat least\s+)(?P<a>{_ENGLISH_PART}(?:\s*(?:and|,)?\s*{_ENGLISH_PART})*)"
    rf"(?!\s+(?:old|ago|later|from now))|\b(?P<b>{_ENGLISH_PART})\s+(?:or more|or longer|straight|long)\b",
    re.I,
)
_ENGLISH_PIECE = re.compile(rf"\b{_ENGLISH_PART}", re.I)
_ENGLISH_REPEATING = re.compile(rf"\brepeat|\bkeep(?: on)? \w+ing\b|\bover and over\b|\bagain and again\b|\b(?:{_AMOUNT})\s+times\b", re.I)
_ENGLISH_UNIT = {"hour": 3600, "minute": 60, "second": 1}


def _english(text: str) -> float:
    total = 0.0
    for match in _ENGLISH_LASTING.finditer(text):
        for amount, unit, half in _ENGLISH_PIECE.findall(match["a"] or match["b"]):
            value = _WORDS.get(amount.lower()) or float(amount)
            total += (value + (0.5 if half else 0)) * _ENGLISH_UNIT[unit.lower()]
    return total


def number(text: str) -> float:
    if text[0].isdigit():
        return float(text)
    if text in _NATIVE:
        return _NATIVE[text]
    total = digit = 0
    for c in text:
        if c in "십백":
            total += (digit or 1) * (10 if c == "십" else 100)
            digit = 0
        else:
            digit = _SINO[c]
    return total + digit


def lasting(text: str) -> int:
    """Seconds the request must go on for; 0 when it names no such time."""
    total = _english(text)
    for match in _LASTING.finditer(text):
        for amount, unit, half in _PART.findall(match[0]):
            total += (number(amount) + (0.5 if half else 0)) * UNIT[unit]
    return min(MAX_TASK_S - 300, round(total))


def time_limit(text: str) -> int:
    return min(MAX_TASK_S, max(TASK_S, lasting(text) + 300))


def repeating(text: str) -> bool:
    return bool(_REPEATING.search(text) or _ENGLISH_REPEATING.search(text)) or lasting(text) > 0
