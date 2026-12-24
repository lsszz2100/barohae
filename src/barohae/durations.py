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
    total = 0.0
    for match in _LASTING.finditer(text):
        for amount, unit, half in _PART.findall(match[0]):
            total += (number(amount) + (0.5 if half else 0)) * UNIT[unit]
    return min(MAX_TASK_S - 300, round(total))


def time_limit(text: str) -> int:
    return min(MAX_TASK_S, max(TASK_S, lasting(text) + 300))


def repeating(text: str) -> bool:
    return bool(_REPEATING.search(text)) or lasting(text) > 0
