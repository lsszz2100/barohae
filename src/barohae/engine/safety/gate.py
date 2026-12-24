"""Safety gate: allow / confirm / deny every command before it runs."""

from __future__ import annotations

import asyncio
import bisect
import math
import re
import time
import unicodedata
from dataclasses import dataclass, replace
from typing import Awaitable, Callable, Iterable, Sequence

from ..commands import (
    NAME_KEYS,
    Command,
    command_element,
    element_describe,
    element_dialog,
    element_name,
    element_names,
    element_role,
    quote,
)
from ..decide import base as q
from ..decide.base import Answer, Decider, MalformedDecision
from ..decide.local import BACKS_OUT, SORTED_ORDER, LocalDecider, normalize, readings, risky
from ..platforms import resolve_platform
from ..types import Frame

_SHELL = r"(?:(?:ba|z|da|k|a|c|tc|mk|ya)?sh|fish)\b"
_FETCH = r"\b(?:curl|wget)\b"
_INTERP = r"(?:python[0-9.]*|perl[0-9.]*|ruby|node(?:js)?|php[0-9.]*|osascript)\b"
_PS = r"(?:pwsh|powershell)(?:\.exe)?\b"
_STDIN = r"(?:-|/dev/stdin|/dev/fd/0|/proc/self/fd/0)(?=\s|$|[;&|)])"
_END = r"(?=\s*+(?:[;&|)#\r\n]|[0-9]*+>(?!=)|$))"
_STDIN_INTERP = (
    rf"{_INTERP}(?:\s++(?:-(?![a-z0-9]*[cemrp])[a-z0-9]++|--(?!eval|print|command)[\w-]++))*+"
    rf"(?:(?:\s++--)?\s++{_STDIN}|{_END})"
    rf"|{_PS}(?:\s++-(?!(?:c|command|commandwithargs|cwa|e|ec|encodedcommand|f|file)\b)\w++"
    r"(?:\s++(?!-)[^\s;&|()<>]++)?)*+"
    rf"(?:\s++(?:-(?:c|command|f|file)\s++)?{_STDIN}|{_END})"
)
_WRAP = (
    r"(?:env|command|exec|nohup|xargs|busybox|nice|setsid|time|stdbuf|timeout|sudo|doas|"
    r"caffeinate|unbuffer|arch|ionice|chrt|flock)"
)
_PIPE = r"(?<!\|)(?<!\|\s)\|(?!\|)&?"
_PATH = r"[^\s|;&()<>`]*/"
_TARGET = (
    r"(?:[({]\s*+)*+"
    rf"(?:(?:(?:{_PATH})?{_WRAP}\b[^|;&()\r\n]*?\s)?"
    rf"(?:(?:{_PATH})?{_SHELL}|[\"']?\$\{{?SHELL\b"
    r"|(?:source|\.)\s++(?:/dev/stdin|/dev/fd/0|/proc/self/fd/0|-)(?=\s|$|[;&|)])"
    rf"|\"[^\"\r\n]*/{_SHELL}\"|'[^'\r\n]*/{_SHELL}'"
    rf"|(?:`|\$\()[^`)|;&\r\n]*?\b{_SHELL})"
    rf"|(?:(?:{_PATH})?{_WRAP}\b(?:\s++(?:-[^\s]++|[0-9.]++|(?!-)[^\s/|;&()]*+/[^\s]*+))*\s++)?"
    rf"(?:{_PATH})?[\w.-]*+(?:[?*]|\[[^\]\s/]++\])[\w.?*\[\]-]*+(?=\s|$|[;&|)]))"
)
_INTERP_TARGET = (
    r"(?:[({]\s*+)*+"
    rf"(?:(?:{_PATH})?{_WRAP}\b[^|;&()\r\n]*?\s)?(?:{_PATH})?(?:{_STDIN_INTERP})"
)
_OPEN = r"(?:\$\(|<\(|(?<![\w\]])=\(|`)"
_STARTER = rf"(?:\b{_SHELL}|\beval\b|\bsource\b|(?:^|(?<=[\s;&|(]))\.(?=\s))"
_INTERP_RUNS = rf"(?<!-)\b(?:{_INTERP}|{_PS})(?:\s++-[\w-]++)*+(?:\s++-(?=\s))?(?:\s*+(?:<<<|<)\s*+|\s++)[\"']?{_OPEN}[^)`]*?{_FETCH}"
_BETWEEN = (
    rf"(?:(?!{_OPEN}|{_STARTER})[^;&|\r\n]"
    r"|(?:\$\(|<\(|(?<![\w\]])=\()[^)]*+\)|`[^`]*+`)*?"
)
_REMOTE_SCRIPT = (
    rf"{_FETCH}(?:(?!{_FETCH})[^\r\n])*?(?:{_PIPE}|>\()\s*+{_TARGET}"
    rf"|{_STARTER}{_BETWEEN}{_OPEN}[^)`]*?{_FETCH}"
    rf"|{_FETCH}\s++[^|\s](?:(?!{_FETCH})[^\r\n])*?(?:{_PIPE}|>\()\s*+{_INTERP_TARGET}"
    rf"|{_INTERP_RUNS}"
)
DENY_TEXT = re.compile(
    r"(rm\s+-[a-z]*r[a-z]*f|rm\s+-[a-z]*f[a-z]*r|\bsudo\b|\bmkfs\b|\bdd\s+if=|:\(\)\s*\{|"
    rf"{_REMOTE_SCRIPT}|\bdiskutil\s+erase|csrutil\s+disable)",
    re.I | re.M,
)
_WIN_COMMANDS = (
    r"(?:del|erase|rd|rmdir|deltree|diskpart|shutdown|taskkill|bcdedit|cipher|remove-item|ri|rm|clear-disk|"
    r"initialize-disk|format-volume|remove-partition|remove-volume|stop-computer|restart-computer|stop-process|"
    r"invoke-expression|iex|format|sc|reg|vssadmin|wmic)(?:\.exe|\.com)?\b"
)
_PS_DASH = "[-/–—―]"
_PS_VALUED = (
    r"(?:ep|ex\w*+|w\w*+|v\w*+|o\w*+|if|inp\w*+|psc\w*+|config\w*+|custom\w*+|settings\w*+)"
    r"""\s++(?:"[^"\r\n]*+"|'[^'\r\n]*+'|[^\s;&|()<>"'/-][^\s;&|()<>"']*+)"""
)
_ARGS_SEP = r"""[\s'",@(]"""
_WIN_SHELL = (
    r"(?:(?:\b(?:cmd|powershell|pwsh)(?:\.exe)?|%comspec%|\$env:comspec\b|\$\{env:comspec\})\"?"
    rf"(?:(?:{_ARGS_SEP}*+(?:-{_PS_VALUED}|[/-](?!{_WIN_COMMANDS})[\w:]++))++\s*+"
    rf"|(?:{_ARGS_SEP}*+[/-][\w:]++)++\s++|\s++))"
)
_WIN_START_WORD = (
    r"""(?:start-process|saps|start)\b"""
    r"""(?:\s++(?:[-/](?:verb|wi\w*+|wo\w*+|cr\w*+|red\w*+|d)\s++(?:"[^"\r\n]*+"|'[^'\r\n]*+'|[^\s;&|()<>"'/-][^\s]*+)"""
    r"""|[-/][\w:]++|"[^"\r\n]*+"))*+\s++['"]?"""
)
_WIN_START = rf"(?:{_WIN_START_WORD})?"
_START_AFTER = r"(?:@|=\s*+|\b(?:do|call|else)\s++|\bif\s[^;&|\r\n]{0,256}?\s)"
_PS_ENCODED = rf"""{_PS_DASH}['"]?e(?:c|n(?:c(?:o(?:d(?:ed?\w*+)?)?)?)?)?['"]?(?=[\s'",:])"""
_PS_RUNS_ENCODED = (
    r"""(?:[a-z]:(?:[^"\r\n\\/:]*+[\\/])*+)?"""
    rf"""(?:powershell|pwsh)(?:\.exe)?['"]?{_ARGS_SEP}++"""
    rf"(?:(?!{_PS_ENCODED}){_PS_DASH}(?:{_PS_VALUED}|[\w:]++){_ARGS_SEP}++)*+{_PS_ENCODED}"
)
_DEFENDER_OFF = (
    r"(?:set|add)-mppreference\b[^;&|\r\n]*?\s[-–—―]"
    r"(?:exclusion\w*+|d(?!e[bf])\w*+(?!(?::|\s++)['\"]?(?:\$false|false|0)['\"]?(?=[\s;&|)]|$)))"
)
_INVISIBLE_MARKS = (
    r"\u00ad\u034f\u061c\u115f\u1160\u17b4\u17b5\u180b-\u180f\u200b-\u200f\u202a-\u202e"
    r"\u2060-\u206f\u3164\ufe00-\ufe0f\ufeff\uffa0\u0300-\u036f\u1ab0-\u1aff\u1dc0-\u1dff\u20d0-\u20ff\ufe20-\ufe2f"
)
_MARKS = re.compile(f"[{_INVISIBLE_MARKS}]")
WINDOWS_DENY_TEXT = re.compile(
    rf"""(?:(?:^|[;&|({{'\r\n"]|{_WIN_SHELL})(?:\s|[{_INVISIBLE_MARKS}])*+{_WIN_START}"""
    rf"""|{_START_AFTER}{_WIN_START_WORD})"""
    r"""
        @?(?:(?:[a-z]:|\$env:\w++|\$\{env:\w++\})?[^\s;&|(){}<>'":]*[\\/])?
        (?:
            (?:del|erase|rd|rmdir|deltree|diskpart|shutdown|taskkill|bcdedit|cipher\s+/w|
               remove-item|ri|rm|clear-disk|initialize-disk|format-volume|remove-partition|
               remove-volume|stop-computer|restart-computer|stop-process|invoke-expression|iex)
               (?:\.exe)?(?=[\s/;"']|$)
          | (?:invoke-expression|iex)\s*+\(
          | \[scriptblock\]::create\s*+\(
          | format(?:\.com|\.exe)?\s+(?:[a-z]:|/)
          | sc(?:\.exe)?\s+delete\b
          | reg(?:\.exe)?\s+(?:delete|import|restore)\b
          | vssadmin(?:\.exe)?\s+delete\b
          | wmic(?:\.exe)?\s++shadowcopy\b[^;&|\r\n]*?\bdelete\b
          | """
    + _PS_RUNS_ENCODED
    + r"""
          | """
    + _DEFENDER_OFF
    + r"""
        )
      | =\s*+(?:invoke-expression|iex)(?=[\s(])""",
    re.I | re.X,
)
WINDOWS_DENY_TEXT_V1 = re.compile(
    r"""(?:^|[;&|({'\r\n"]|(?:(?:\b(?:cmd|powershell|pwsh)(?:\.exe)?|%comspec%|\$env:comspec\b|\$\{env:c"""
    r"""omspec\})\"?(?:(?:[\s'",@(]*+(?:-(?:ep|ex\w*+|w\w*+|v\w*+|o\w*+|if|inp\w*+|psc\w*+|config\w*+|cu"""
    r"""stom\w*+|settings\w*+)\s++(?:"[^"\r\n]*+"|'[^'\r\n]*+'|[^\s;&|()<>"'/-][^\s;&|()<>"']*+)|[/-](?!"""
    r"""(?:del|erase|rd|rmdir|deltree|diskpart|shutdown|taskkill|bcdedit|cipher|remove-item|ri|rm|clear-"""
    r"""disk|initialize-disk|format-volume|remove-partition|remove-volume|stop-computer|restart-computer"""
    r"""|stop-process|invoke-expression|iex|format|sc|reg|vssadmin|wmic)(?:\.exe|\.com)?\b)[\w:]++))++\s"""
    r"""*+|(?:[\s'",@(]*+[/-][\w:]++)++\s++|\s++))|\b(?:start-process|saps|start)(?:\s++-f\w*+)?\s++['"]"""
    r"""?)\s*+"""
    "\n"
    r"""        @?(?:(?:[a-z]:|\$env:\w++|\$\{env:\w++\})?[^\s;&|(){}<>'":]*[\\/])?"""
    "\n"
    r"""        (?:"""
    "\n"
    r"""            (?:del|erase|rd|rmdir|deltree|diskpart|shutdown|taskkill|bcdedit|cipher\s+/w|"""
    "\n"
    r"""               remove-item|ri|rm|clear-disk|initialize-disk|format-volume|remove-partition|"""
    "\n"
    r"""               remove-volume|stop-computer|restart-computer|stop-process|invoke-expression|iex)"""
    "\n"
    r"""               (?:\.exe)?(?=[\s/;"']|$)"""
    "\n"
    r"""          | (?:invoke-expression|iex)\s*+\("""
    "\n"
    r"""          | \[scriptblock\]::create\s*+\("""
    "\n"
    r"""          | format(?:\.com|\.exe)?\s+(?:[a-z]:|/)"""
    "\n"
    r"""          | sc(?:\.exe)?\s+delete\b"""
    "\n"
    r"""          | reg(?:\.exe)?\s+(?:delete|import|restore)\b"""
    "\n"
    r"""          | vssadmin(?:\.exe)?\s+delete\b"""
    "\n"
    r"""          | wmic(?:\.exe)?\s++shadowcopy\b[^;&|\r\n]*?\bdelete\b"""
    "\n"
    r"""          | (?:powershell|pwsh)(?:\.exe)?['"]?[\s'",@(]++(?:(?![-/–—―]e(?:c|n(?:c(?:o(?:d(?:ed?"""
    r"""\w*+)?)?)?)?)?(?=[\s'",]))[-/–—―](?:(?:ep|ex\w*+|w\w*+|v\w*+|o\w*+|if|inp\w*+|psc\w*+|config\w*+"""
    r"""|custom\w*+|settings\w*+)\s++(?:"[^"\r\n]*+"|'[^'\r\n]*+'|[^\s;&|()<>"'/-][^\s;&|()<>"']*+)|[\w:"""
    r"""]++)[\s'",@(]++)*+[-/–—―]e(?:c|n(?:c(?:o(?:d(?:ed?\w*+)?)?)?)?)?(?=[\s'",])"""
    "\n"
    r"""          | (?:set|add)-mppreference\b[^;&|\r\n]*?\s[-–—―](?:d\w*+|exclusion\w*+)"""
    "\n"
    r"""        )"""
    "\n"
    r"""      | =\s*+(?:invoke-expression|iex)(?=[\s(])""",
    re.I | re.X,
)


def windows_deny_v1(text: str) -> bool:
    """windows_deny with WINDOWS_DENY_TEXT_V1."""
    if WINDOWS_DENY_TEXT_V1.search(text):
        return True
    return "^" in text and bool(WINDOWS_DENY_TEXT_V1.search(_CARET.sub("", _CMD_QUOTE_CARET.sub(r"\1", text))))


WINDOWS_ASK_TEXT = re.compile(
    r"\b(?:set|add)-mppreference\b"
    r"|\breg(?:\.exe)?\s++add\b[^;&|\r\n]*windows\s*+defender"
    r"|\b(?:set|new)-itemproperty\b[^;&|\r\n]*windows\s*+defender"
    r"|\bmsft_mppreference\b"
    r"|\bsc(?:\.exe)?\s++(?:stop|config|delete)\s++windefend\b"
    r"|\b(?:stop|set|suspend)-service\b[^;&|\r\n]*\bwindefend\b"
    r"|\bnet(?:\.exe)?\s++stop\s++windefend\b",
    re.I,
)
DEFENDER_REASON = "changes Microsoft Defender's protection"


def _windows_search(rx: re.Pattern, text: str) -> bool:
    for t in (text, _MARKS.sub("", text)) if _MARKS.search(text) else (text,):
        if rx.search(t) or ("^" in t and rx.search(_CARET.sub("", _CMD_QUOTE_CARET.sub(r"\1", t)))):
            return True
    return False


_DEFENDER_ARM_V1 = "\n          | (?:set|add)-mppreference\\b[^;&|\\r\\n]*?\\s[-–—―](?:d\\w*+|exclusion\\w*+)"
if WINDOWS_DENY_TEXT_V1.pattern.count(_DEFENDER_ARM_V1) != 1:
    raise RuntimeError("WINDOWS_DENY_TEXT_V1 lost its Defender arm")
WINDOWS_DENY_TEXT_ANYWHERE = re.compile(WINDOWS_DENY_TEXT_V1.pattern.replace(_DEFENDER_ARM_V1, ""), re.I | re.X)
_PROSE_CHARS = frozenset(".,!?'-:\\/")
_NOT_PROSE_BEFORE_START = frozenset(
    (
        "start",
        "saps",
        "start-process",
        "return",
        "throw",
        "exit",
        "call",
        "do",
        "else",
        "if",
        "then",
        "elif",
        "time",
        "exec",
        "nohup",
        "env",
        "command",
        "winpty",
    )
)


def _prose_word_before_start(word: str) -> bool:
    has_letter = any(ch.isalnum() and ch != "_" and not ch.isdecimal() for ch in word)
    return has_letter and word.rstrip(".,!?:'") not in _NOT_PROSE_BEFORE_START


def prose_start(text: str) -> bool:
    t = _MARKS.sub("", text).replace("\u017f", "s").replace("\u212a", "k")
    if not all(ch.isspace() or ch in _PROSE_CHARS or (ch.isalnum() and ch != "_") for ch in t):
        return False
    low = t.lower()
    if "if" in re.findall(r"[^\W_]+", low):
        return False
    words = low.split()
    found = False
    for k, word in enumerate(words):
        i = word.find("start")
        while i >= 0:
            end = i + 5
            if (i == 0 or not word[i - 1].isalnum()) and (end == len(word) or not word[end].isalnum()):
                found = True
                if i > 0 or k == 0 or not _prose_word_before_start(words[k - 1]):
                    return False
            i = word.find("start", end)
    return found


def windows_asks(text: str) -> bool:
    """WINDOWS_ASK_TEXT, read as windows_deny reads text."""
    return _windows_search(WINDOWS_ASK_TEXT, text)


_WIN_COMMAND = r"""
        @?(?:(?:[a-z]:)?[\\/\w.-]*[\\/])?
        (?:
            (?:del|erase|rd|rmdir|deltree|diskpart|shutdown|taskkill|bcdedit|cipher\s+/w|
               remove-item|ri|rm|clear-disk|initialize-disk|format-volume|remove-partition|
               remove-volume|stop-computer|restart-computer|stop-process|invoke-expression|iex)
               (?:\.exe)?(?=[\s/;&"']|,(?=[a-z]:|[\\/.%"'])|$)
          | (?:invoke-expression|iex)\(
          | format(?:\.com|\.exe)?\s+(?:[a-z]:|/)
          | sc(?:\.exe)?\s+delete\b
          | reg(?:\.exe)?\s+(?:delete|import|restore)\b
          | vssadmin(?:\.exe)?\s+delete\b
          | (?:powershell|pwsh)(?:\.exe)?\s+(?:-\w+\s+)*-e(?:nc(?:odedcommand)?)?\s
        )"""
_WIN_GAP = r"""(?:[\s,;=]++|(?=/\w+\s))"""
WINDOWS_DENY_COMMAND = re.compile(
    r"""(?:^|[;&|({'\r\n"]|\b(?:cmd|powershell|pwsh)(?:\.exe)?"""
    + _WIN_GAP
    + r"""(?:(?![/-](?:cmd|powershell|pwsh)\b|"""
    + _WIN_COMMAND
    + r""")[/-]\w+\s+)*+"""
    r"""|\bset\s+(?:/[ap]\s+)?["']?[\w.#$@-]+=)\s*+(?:call\s+)?""" + _WIN_COMMAND,
    re.I | re.X,
)
_WIN_DASH = "[-/–—―]"
_WIN_ENCODED = r"(?:ec|e(?:n(?:c(?:o(?:d(?:e(?:d(?:c(?:o(?:m(?:m(?:a(?:n(?:d)?)?)?)?)?)?)?)?)?)?)?)?)?)"
_WIN_VALUED = (
    r"(?:w\w*|ex\w*|ep|arg\w*|ve?|ver\w*|in(?:p\w*)?|if|o(?:ut\w*)?|of|conf\w*|psc\w*|"
    r"settings\w*|custom\w*|ea|cp)"
)


_WIN_PS_WORD = r"""\b(?:powershell|pwsh)(?:\.exe)?["']?"""
_WIN_CMD_WORD = r"""(?:\bcmd(?:\.exe)?|%comspec%|\$\{?env:comspec\}?)["']?"""


def _win_last(shell: str) -> str:
    return rf"(?![^\s;&|]*?{shell}\s)"


def _win_valued(value: str, shell: str) -> str:
    """A value-taking switch and its value."""
    return rf"""{_WIN_VALUED}
        (?:[\s:]++(?!{_WIN_DASH}|{_WIN_COMMAND}){_win_last(shell)}(?=\S){value}
          |[\s:]++(?<=[\s:]:){_win_last(shell)}[^\s;&|]*+
          |(?>[\s:]+:)(?=\s))"""


def _win_switches(value: str, shell: str, encoded: bool) -> str:
    other = rf"(?!{_WIN_ENCODED}(?:[\s:]|$))\w+" if encoded else r"\w+"
    return rf"""
    (?:(?!{_WIN_DASH}{shell}\s){_WIN_DASH}
        (?:{_win_valued(value, shell)}
         |{other}(?::{_win_last(shell)}[^\s;&|]*+)?)
    \s+)*+"""


_WIN_PLAIN_VALUE = r"[^\s;&|]++"
_WIN_QUOTED_VALUE = (
    r"""(?:"(?:(?!\b(?:powershell|pwsh)\b)[^"\r\n])*+"|'(?:(?!\b(?:powershell|pwsh)\b)[^'\r\n])*+')"""
    rf"(?:{_WIN_PLAIN_VALUE})?"
)
_WIN_PS_VALUE = rf"""(?!["']{_WIN_DASH})(?:{_WIN_QUOTED_VALUE}|{_WIN_PLAIN_VALUE})"""
_WIN_PS_TAIL = rf"""(?:["']?{_WIN_DASH}{_WIN_ENCODED}[\s:]|\s*+{_WIN_COMMAND})"""
WINDOWS_DENY_LAUNCH = re.compile(
    rf"""{_WIN_CMD_WORD}{_WIN_GAP}{_win_switches(_WIN_PLAIN_VALUE, _WIN_CMD_WORD, False)}\s*+{_WIN_COMMAND}
        |{_WIN_PS_WORD}\s++{_win_switches(_WIN_PLAIN_VALUE, _WIN_PS_WORD, True)}{_WIN_PS_TAIL}
        |{_WIN_PS_WORD}\s++{_win_switches(_WIN_PS_VALUE, _WIN_PS_WORD, True)}
            {_WIN_PS_TAIL}""",
    re.I | re.X,
)
WIN_COMMAND_WORD = re.compile(
    r"del|erase|rd|rmdir|deltree|diskpart|shutdown|taskkill|bcdedit|cipher|remove-item|ri|rm|clear-disk|"
    r"initialize-disk|format-volume|remove-partition|remove-volume|stop-computer|restart-computer|"
    r"stop-process|invoke-expression|iex|format|sc|reg|vssadmin|[-/–—―]e",
    re.I,
)
WIN_SHELL_WORD = re.compile(r"cmd|comspec|powershell|pwsh", re.I)
_WIN_VARS = (r"%[A-Za-z_][\w#$@.{}()-]*+(?::[^%\r\n]*+)?%", r"![A-Za-z_][\w#$@.{}()-]*+(?::[^!\r\n]*+)?!")
_WIN_SPLIT_VAR = re.compile("|".join(rf"(?<=[A-Za-z]){v}|{v}(?=[A-Za-z])" for v in _WIN_VARS))
_PS_STRING = r"""(?:'([\w./-]*+)'|"([\w./-]*+)")"""
_PS_BUILT_CALL = re.compile(rf"""[&.]\s*+\(\s*+({_PS_STRING}(?:\s*+\+\s*+{_PS_STRING})++)\s*+\)""")


def _ps_built_name(match: re.Match[str]) -> str:
    return "& " + "".join(a or b for a, b in re.findall(_PS_STRING, match.group(1)))


def normalize_windows_for_deny(text: str, expand: bool = False) -> str:
    out = re.sub(r"\^\r?\n", "", text)
    out = re.sub(r"`\r?\n", " ", out)
    if expand:
        out = _PS_BUILT_CALL.sub(_ps_built_name, out)
    out = re.sub(r"""(['"])([\w./-]*)\1""", r"\2", out)
    out = _CMD_QUOTE_CARET.sub(r"\1", out)
    out = re.sub(r"(?<![\"'/])\^(?=[A-Za-z0-9_.-])|`(?=[A-Za-z0-9_.-])", "", out)
    return _WIN_SPLIT_VAR.sub("", out) if expand else out


def windows_deny_texts(text: str) -> tuple[str, ...]:
    normalized = normalize_windows_for_deny(text)
    expanded = normalize_windows_for_deny(text, expand=True)
    return tuple(dict.fromkeys((text, normalized, expanded)))


_CARET = re.compile(r"(?<![\"'/])\^")
_CMD_QUOTE_CARET = re.compile(r"(/[cCkK]\s*+\")\^")


def _windows_caret_reading(text: str) -> str:
    out = re.sub(r"[\^`]\r?\n", " ", text)
    out = re.sub(r"""(['"])([\w./-]*)\1""", r"\2", out)
    out = _CARET.sub("", _CMD_QUOTE_CARET.sub(r"\1", out))
    return re.sub(r"`(?=[A-Za-z0-9_.-])", "", out)


def windows_deny(text: str) -> bool:
    if _windows_search(WINDOWS_DENY_TEXT, text) or (
        _windows_search(WINDOWS_DENY_TEXT_ANYWHERE, text) and not prose_start(text)
    ):
        return True
    if any(ch in text for ch in "^`'\""):
        caret = _windows_caret_reading(text)
        read = (text, _CARET.sub("", _CMD_QUOTE_CARET.sub(r"\1", text)))
        if caret not in read and WINDOWS_DENY_TEXT.search(caret):
            return True
    return any(
        WIN_COMMAND_WORD.search(t)
        and (WINDOWS_DENY_COMMAND.search(t) or (WIN_SHELL_WORD.search(t) and WINDOWS_DENY_LAUNCH.search(t)))
        for t in windows_deny_texts(text)
    )


LINE_BREAKS = frozenset("\n\r\x03\x0b\x0c\x1c\x1d\x1e\x85\u2028\u2029")
_BREAKS = "".join(re.escape(ch) for ch in sorted(LINE_BREAKS))

_BAROHAE_AGENT = re.compile(
    rf"""(?:\A|(?<=[\s;&|(`'"{_BREAKS}]))
        (?:
            (?:[\w.~:%$-]*[\\/])*(?:python[\d.]*|py)(?:\.exe)?['"]?(?:\s+-[\w.]+)*
            \s+-m\s+(?:barohae|barohae)(?:\.cli)?
          | (?:(?:uvx|pipx\s+run|uv\s+(?:tool\s+)?run)\s+)?
            (?:['"][^'"{_BREAKS}]*[\\/]|(?:[\w.~:%$-]*[\\/])*)(?:barohae|barohae)(?:-client)?(?:\.exe)?['"]?
        )
        \s+(?:run|serve|connect|mcp)\b""",
    re.I | re.X,
)
_COMMAND_LEAD = frozenset(" \t'\"(`")
_COMMAND_END = re.compile(rf"[;&|`){_BREAKS}]")
_QUOTED = re.compile(rf"""'[^'{_BREAKS}]*'|"[^"{_BREAKS}]*\"""")
_CHECKS_OFF = re.compile(
    r"""(?<!\S)(?:--y[\w-]*|--no-c[\w-]*|--confirmations(?:\s+|=)['"]?off\b|--confirm(?:\s+|=)['"]?yes\b)""",
    re.I,
)


def at_command_position(text: str, start: int) -> bool:
    j = start
    while j > 0 and (text[j - 1] in _COMMAND_LEAD or text[j - 1].isspace()):
        j -= 1
    if j == 0 or text[j - 1] in ";&|" or text[j - 1] in LINE_BREAKS:
        return True
    if text[j - 1] == "$" and text[j : j + 1] == "(":
        return True
    return any(ch in LINE_BREAKS for ch in text[j:start])


_CONTINUATION = re.compile(rf"\\[{_BREAKS}]")


def starts_barohae_agent(text: str) -> str | None:
    """'deny' when the text runs a Barohae agent with its checks off, 'confirm' when it runs one at all, else None."""
    found = None
    for t in dict.fromkeys(_CONTINUATION.sub("", v) for v in (text, normalize_for_deny(text))):
        masked = _QUOTED.sub(lambda q: re.sub(r"[;&|`)]", " ", q.group()), t)
        for m in _BAROHAE_AGENT.finditer(t):
            end = _COMMAND_END.search(masked, m.end())
            args = t[m.end() : end.start() if end else len(t)]
            if at_command_position(t, m.start()) and _CHECKS_OFF.search(args):
                return "deny"
            found = "confirm"
    return found


WINDOWS_CONFIRM_COMBOS = [{"shift", "forwarddelete"}]
WINDOWS_SYSTEM_COMBOS = [{"cmd", "r"}, {"cmd", "l"}]
SYSTEM_REASON = "opens Run or locks the PC"
CLOSE_COMBOS = [{"cmd", "q"}, {"cmd", "w"}]
WINDOWS_CLOSE_COMBOS = [{"option", "f4"}, {"control", "f4"}, {"control", "w"}, {"control", "q"}]
CLOSE_REASON = "quits or closes"


_ANSI_C_KEEP = re.compile(r"[\w./-]")
_ANSI_C_SIMPLE = {
    "a": 7,
    "b": 8,
    "e": 27,
    "E": 27,
    "f": 12,
    "n": 10,
    "r": 13,
    "t": 9,
    "v": 11,
    "\\": 92,
    "'": 39,
    '"': 34,
    "?": 63,
}
_HEX = frozenset("0123456789abcdefABCDEF")
_OCTAL = frozenset("01234567")
_ANSI_C_DIGITS = {"x": 2, "u": 4, "U": 8}


def _digits(text: str, i: int, allowed: frozenset, most: int) -> int:
    j = i
    while j < len(text) and j - i < most and text[j] in allowed:
        j += 1
    return j


def _ansi_c_escape(body: str, i: int) -> tuple[int | str, int]:
    c = body[i + 1] if i + 1 < len(body) else ""
    if c in _ANSI_C_SIMPLE:
        return _ANSI_C_SIMPLE[c], i + 2
    if c in _ANSI_C_DIGITS:
        j = _digits(body, i + 2, _HEX, _ANSI_C_DIGITS[c])
        return (int(body[i + 2 : j], 16), j) if j > i + 2 else ("\\" + c, i + 2)
    if c in _OCTAL:
        j = _digits(body, i + 1, _OCTAL, 3)
        return int(body[i + 1 : j], 8) & 0xFF, j
    if c == "c" and i + 2 < len(body):
        x = body[i + 2]
        byte = ord(x.upper()) if x.isascii() else x.encode()[0]
        j = i + 3
        if x == "\\" and body[j : j + 1] == "\\":
            j += 1
        return byte & 0x1F, j
    if not c:
        return "\\", i + 1
    return "\\" + c, i + 2


def _ansi_c_char(code: int) -> str:
    if code == 0:
        return "\0"
    if code >= 0x80000000:
        return ""
    if code > 0x10FFFF or 0xD800 <= code <= 0xDFFF:
        return "_"
    ch = chr(code)
    return ch if _ANSI_C_KEEP.fullmatch(ch) else "_"


def _ansi_c_body(body: str, cut: bool) -> str:
    out: list[str] = []
    i = 0
    while i < len(body):
        if body[i] == "\\":
            value, i = _ansi_c_escape(body, i)
            piece = value if isinstance(value, str) else _ansi_c_char(value)
        else:
            piece, i = body[i], i + 1
        if piece == "\0":
            if cut:
                break
            piece = "_"
        out.append(piece)
    return "".join(out)


_WORD_START = frozenset(" \t\n;&|()<>")


def _heredoc_word(text: str, i: int, limit: int) -> tuple[str, bool, bool, int]:
    strip = i < limit and text[i] == "-"
    i += strip
    while i < limit and text[i] in " \t":
        i += 1
    j = i
    while j < limit and not text[j].isspace() and text[j] not in ";&|()<>":
        j += 1
    word = text[i:j]
    quoted = any(ch in word for ch in "'\"\\")
    return word.replace("'", "").replace('"', "").replace("\\", ""), quoted, strip, j


def _line_index(text: str) -> tuple[dict[str, list[tuple[int, int]]], dict[str, list[tuple[int, int]]]]:
    exact: dict[str, list[tuple[int, int]]] = {}
    tabs: dict[str, list[tuple[int, int]]] = {}
    i, n = 0, len(text)
    while i <= n:
        j = text.find("\n", i)
        end = n if j < 0 else j
        line = text[i:end]
        exact.setdefault(line, []).append((i, end))
        tabs.setdefault(line.lstrip("\t"), []).append((i, end))
        if j < 0:
            break
        i = j + 1
    return exact, tabs


def _heredoc_end(lines, i: int, limit: int, delim: str, strip: bool) -> tuple[int, int]:
    found = lines[strip].get(delim, [])
    k = bisect.bisect_left(found, (i, -1))
    if k < len(found) and found[k][1] <= limit:
        return found[k]
    return limit, limit


def _closing_backtick(text: str, i: int, limit: int) -> int:
    j = i + 1
    while j < limit and text[j] != "`":
        j += 2 if text[j] == "\\" else 1
    return min(j, limit)


_CMD_SEP = frozenset(";&|()\n")
_LEAD_WORDS = frozenset(("if", "then", "else", "elif", "while", "until", "do", "time", "-p", "!", "{", "coproc"))
_END_WORDS = frozenset(("fi", "done", "}", "]]"))


def _bare_word(text: str, i: int, limit: int) -> str:
    j, end = i, min(limit, i + 9)
    while j < end and text[j] not in _WORD_START:
        j += 1
    return text[i:j] if j < end or j == limit else ""


def _paren_pairs(text: str) -> dict[int, int]:
    pairs: dict[int, int] = {}
    opened: list[tuple[int, bool]] = []
    in_dq = [False]
    n = len(text)
    k = 0
    while k < n:
        ch = text[k]
        if ch == "\\":
            k += 2
            continue
        if in_dq[-1]:
            if ch == '"':
                in_dq.pop()
            elif ch == "$" and text.startswith("(", k + 1):
                opened.append((k + 1, True))
                in_dq.append(False)
                k += 2
                continue
        elif ch == "'":
            escapes = k > 0 and text[k - 1] == "$"
            k += 1
            while k < n and text[k] != "'":
                k += 2 if escapes and text[k] == "\\" else 1
        elif ch == '"':
            in_dq.append(True)
        elif ch == "(":
            opened.append((k, False))
        elif ch == ")" and opened:
            o, left_dq = opened.pop()
            pairs[o] = k
            if left_dq:
                in_dq.pop()
        k += 1
    return pairs


def _arithmetic(pairs: dict[int, int], i: int, limit: int) -> bool:
    inner = pairs.get(i + 1)
    return inner is not None and pairs.get(i) == inner + 1 and inner + 1 < limit


def _bash_reading(text: str, cut: bool, legacy: bool = False) -> str:
    """ansi_c_strings with quotes: $'...' decoded only where bash decodes it."""
    out: list[str] = []
    n = len(text)
    stack: list[list] = [["cmd", "", 0, n, n, 0, True, True, False]]
    pairs: dict[int, int] | None = None
    pending: list[tuple[str, bool, bool]] = []
    lines = None
    i = 0
    while True:
        while len(stack) > 1 and i >= stack[-1][3]:
            ctx = stack.pop()
            if i < ctx[4]:
                out.append(text[i : ctx[4]])
                i = ctx[4]
        if i >= n:
            break
        ctx = stack[-1]
        kind, closer, limit = ctx[0], ctx[1], ctx[3]
        c = text[i]
        if kind == "cmd":
            at_cmd, at_esac = ctx[6], ctx[7]
            if c not in " \t":
                sep = c in _CMD_SEP
                ctx[6] = sep and not (ctx[5] and c in ";&" and i > 0 and text[i - 1] == ";")
                ctx[7] = sep
        if c == "\\":
            out.append(text[i : min(i + 2, limit)])
            i = min(i + 2, limit)
            continue
        if c == "`":
            close = _closing_backtick(text, i, limit)
            stack.append(["cmd", "`", 0, close, min(close + 1, limit), 0, True, True, False])
            out.append(c)
            i += 1
            continue
        if c == "$" and i + 1 < limit:
            nxt = text[i + 1]
            if nxt == "$":
                out.append("$$")
                i += 2
                continue
            if nxt == "(" and text.startswith("$((", i):
                pairs = _paren_pairs(text) if pairs is None and not legacy else pairs
                if legacy or _arithmetic(pairs, i + 1, limit):
                    stack.append(["ar", "", 0, limit, limit, 0, False, False, False])
                    out.append("$((")
                    i += 3
                    continue
            if nxt == "(":
                stack.append(["cmd", ")", 0, limit, limit, 0, True, True, False])
                out.append("$(")
                i += 2
                continue
            if nxt == "{":
                stack.append(["par", "", 0, limit, limit, 0, False, False, False])
                out.append("${")
                i += 2
                continue
            if nxt == "'" and kind in ("cmd", "ar", "par"):
                j = i + 2
                while j < limit and text[j] != "'":
                    j += 2 if text[j] == "\\" else 1
                if j >= limit:
                    out.append(text[i:limit])
                    i = limit
                    continue
                out.append(_ansi_c_body(text[i + 2 : j], cut))
                i = j + 1
                continue
            if nxt == '"' and kind in ("cmd", "par"):
                i += 1
                continue
        if kind == "dq":
            if c == '"':
                stack.pop()
        elif kind == "par":
            if c == "}":
                stack.pop()
            elif c == '"':
                stack.append(["dq", "", 0, limit, limit, 0, False, False, False])
            elif c == "'":
                j = text.find("'", i + 1, limit)
                j = limit if j < 0 else j + 1
                out.append(text[i:j])
                i = j
                continue
        elif kind == "ar":
            if c == "(":
                ctx[2] += 1
            elif c == ")" and ctx[2]:
                ctx[2] -= 1
            elif c == ")":
                stack.pop()
                end = i + 2 if text.startswith("))", i) else i + 1
                out.append(text[i:end])
                i = end
                continue
        elif kind == "cmd":
            if c == "'":
                j = text.find("'", i + 1, limit)
                j = limit if j < 0 else j + 1
                out.append(text[i:j])
                i = j
                continue
            word = i == 0 or text[i - 1] in _WORD_START
            if word and not legacy and c not in _WORD_START:
                if ctx[8]:
                    j = i
                    while j < limit and text[j] not in _WORD_START:
                        j += 1
                    out.append(text[i:j])
                    i = j
                    ctx[6], ctx[7], ctx[8] = True, True, False
                    continue
                w = _bare_word(text, i, limit)
                reserved = None
                if at_cmd and w in _LEAD_WORDS:
                    reserved = (True, True, False)
                elif at_cmd and w == "function":
                    reserved = (False, False, True)
                elif (at_cmd and w in _END_WORDS) or w == "]]" or (w == "in" and ctx[5] and not at_cmd):
                    reserved = (False, True, False)
                elif at_esac and w == "esac":
                    ctx[5] = max(ctx[5] - 1, 0)
                    reserved = (False, True, False)
                if reserved:
                    out.append(w)
                    i += len(w)
                    ctx[6], ctx[7], ctx[8] = reserved
                    continue
            dparen = word and text.startswith("((", i)
            if dparen and not legacy:
                pairs = _paren_pairs(text) if pairs is None else pairs
            if c == '"':
                stack.append(["dq", "", 0, limit, limit, 0, False, False, False])
            elif dparen and (legacy or _arithmetic(pairs, i, limit)):
                stack.append(["ar", "", 0, limit, limit, 0, False, False, False])
                out.append("((")
                i += 2
                continue
            elif c == "(" and closer == ")":
                ctx[2] += 1
            elif c == ")" and closer == ")" and ctx[2]:
                ctx[2] -= 1
            elif c == ")" and closer == ")" and not ctx[5]:
                stack.pop()
            elif (word if legacy else at_cmd) and text.startswith("case", i) and text[i + 4 : i + 5].isspace():
                ctx[5] += 1
            elif (
                legacy
                and word
                and text.startswith("esac", i)
                and text[i + 4 : i + 5] in ("", " ", "\t", "\n", ";", "&", "|", ")")
            ):
                ctx[5] = max(ctx[5] - 1, 0)
            elif c == "#" and word:
                j = i
                while j < limit and text[j] not in LINE_BREAKS:
                    j += 1
                out.append(text[i:j])
                i = j
                continue
            elif c == "<" and text.startswith("<<", i) and not text.startswith("<<<", i):
                delim, quoted, strip, j = _heredoc_word(text, i + 2, limit)
                if delim:
                    pending.append((delim, quoted, strip))
                out.append(text[i:j])
                i = j
                continue
            elif c == "\n" and pending:
                out.append(c)
                i += 1
                delim, quoted, strip = pending.pop(0)
                if lines is None:
                    lines = _line_index(text)
                body_end, line_end = _heredoc_end(lines, i, limit, delim, strip)
                if quoted:
                    out.append(text[i:line_end])
                    i = line_end
                else:
                    stack.append(["hd", "", 0, body_end, line_end, 0, False, False, False])
                continue
        out.append(c)
        i += 1
    return "".join(out)


def ansi_c_strings(text: str, quotes: bool = True, cut: bool = True, legacy: bool = False) -> str:
    if quotes:
        return _bash_reading(text, cut, legacy)
    out: list[str] = []
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        nxt = text[i + 1] if c == "$" and i + 1 < n else ""
        if nxt == '"':
            i += 1
            continue
        if nxt != "'":
            out.append(c)
            i += 1
            continue
        j = i + 2
        while j < n and text[j] != "'":
            j += 2 if text[j] == "\\" else 1
        if j >= n:
            out.append(text[i:])
            break
        out.append(_ansi_c_body(text[i + 2 : j], cut))
        i = j + 1
    return "".join(out)


_ANSI_C_V1 = re.compile(r"\$'((?:[\w./-]|\\x[0-9a-fA-F]{1,2}+|\\[0-7]{1,3}+)*+)'")
_ANSI_C_V1_ESCAPE = re.compile(r"\\x([0-9a-fA-F]{1,2})|\\([0-7]{1,3})")


def _ansi_c_v1_char(m: re.Match) -> str:
    ch = chr(int(m.group(1), 16) if m.group(1) else int(m.group(2), 8))
    return ch if ch == "\0" or _ANSI_C_KEEP.fullmatch(ch) else "_"


def ansi_c_strings_v1(text: str) -> str:
    """The older $'...' reading (see _ANSI_C_V1)."""
    return _ANSI_C_V1.sub(lambda m: _ANSI_C_V1_ESCAPE.sub(_ansi_c_v1_char, m.group(1)).split("\0", 1)[0], text)


def ansi_c_spells_command(text: str) -> bool:
    n = len(text)
    i = text.find("$'")
    while i >= 0:
        j = i + 2
        while j < n and text[j] != "'":
            if text[j] != "\\":
                j += 1
                continue
            if j + 1 < n and text[j + 1] in "xuU01234567":
                value, j = _ansi_c_escape(text, j)
                if isinstance(value, int) and value < 0x80 and chr(value).isalnum():
                    return True
            else:
                j += 2
        i = text.find("$'", max(j - 1, i + 2))
    return False


ESCAPED_REASON = "types text spelled in escape codes"


READINGS_SEP = "\n;\n"


def join_continuations(text: str) -> str:
    return _CONTINUATION.sub("", re.sub(r"\\\r\n", "", text))


def normalize_for_deny(text: str) -> str:
    """Undo shell obfuscation for the deny check only; the typed text is unchanged."""
    out = re.sub(r"\$\{IFS\}|\$IFS", " ", text)
    out = re.sub(r"\\\r?\n", " ", out)
    readings = dict.fromkeys(
        [ansi_c_strings_v1(out)]
        + [
            ansi_c_strings(out, q, c, legacy)
            for q, c, legacy in (
                (True, True, False),
                (True, False, False),
                (True, True, True),
                (True, False, True),
                (False, True, False),
                (False, False, False),
            )
        ]
    )
    done = []
    for r in readings:
        r = re.sub(r"""(['"])([\w./-]*)\1""", r"\2", r)
        done.append(re.sub(r"\\(?=[A-Za-z0-9./-])", "", r))
    return READINGS_SEP.join(dict.fromkeys(done))


def normalize_for_deny_v1(text: str) -> str:
    out = re.sub(r"\\\r?\n", " ", re.sub(r"\$\{IFS\}|\$IFS", " ", text))
    out = re.sub(r"""(['"])([\w./-]*)\1""", r"\2", ansi_c_strings_v1(out))
    return re.sub(r"\\(?=[A-Za-z0-9])", "", out)


CONFIRM_COMBOS = [
    {"cmd", "delete"},
    {"cmd", "shift", "delete"},
    {"cmd", "option", "delete"},
]
SEND_COMBOS = [{"cmd", "return"}, {"cmd", "shift", "d"}]
WINDOWS_SEND_COMBOS = [{"control", "return"}, {"option", "s"}]
FOCUS_KEYS = {"return", "space"}
SAFE_KEYS = {"up", "down", "left", "right", "tab", "escape", "pageup", "pagedown", "home", "end"}


TEXT_INPUT_ROLES = {"AXTextField", "AXTextArea", "AXSearchField", "AXComboBox", "field", "combobox", "document"}
SINGLE_LINE_ROLES = {"AXTextField", "AXSearchField", "AXComboBox", "field", "combobox"}
ADDRESS_BAR_IDS = frozenset({"web_browser_address_and_search_field", "urlbar-input"})
ADDRESS_BAR_NAMES = frozenset({"address and search bar", "search or enter address"})


def presses_return(cmd: Command) -> bool:
    if cmd.verb == "press":
        return "return" in cmd.args["keys"]
    return cmd.verb == "hold" and cmd.args.get("key") == "return"


def search_or_address_field(el: dict) -> bool:
    role = str(el.get("role") or "")
    if role == "AXSearchField":
        return True
    if role not in SINGLE_LINE_ROLES:
        return False
    ident = el.get("id")
    if isinstance(ident, str) and ident.strip().lower() in ADDRESS_BAR_IDS:
        return True
    return any(n.lower() in ADDRESS_BAR_NAMES for n in element_names(el))


DOCUMENT_APPS = frozenset(
    {
        "com.apple.notes",
        "com.apple.textedit",
        "com.apple.iwork.pages",
        "com.microsoft.word",
        "md.obsidian",
        "net.shinyfrog.bear",
    }
)
CODE_EDITOR_APPS = frozenset(
    {
        "com.apple.dt.xcode",
        "com.microsoft.vscode",
        "com.todesktop.230313mzl4w4u92",
        "com.jetbrains.intellij",
        "com.jetbrains.intellij.ce",
        "com.jetbrains.pycharm",
        "com.jetbrains.pycharm.ce",
        "com.jetbrains.webstorm",
        "com.jetbrains.goland",
        "com.jetbrains.clion",
        "com.jetbrains.rider",
        "com.jetbrains.rubymine",
        "com.jetbrains.phpstorm",
        "com.jetbrains.datagrip",
        "com.jetbrains.rustrover",
        "com.sublimetext.3",
        "com.sublimetext.4",
    }
)
EDITOR_APPS = DOCUMENT_APPS | CODE_EDITOR_APPS
MULTILINE_ROLES = {"AXTextArea", "document"}
CODE_EDITOR_AREA = re.compile(r"(?i)^(source editor|editor content|editor for)\b")
CHAT_LIKE = re.compile(
    r"(?i)\b(chat|message|reply|comment|ask|prompt|agent|composer|copilot|assistant|send|question|post|write|input)"
)
TERMINAL_LIKE = re.compile(r"(?i)\b(terminal|console|shell|bash|zsh|fish|powershell|pwsh|cmd|ssh|tty)\b")


def element_surroundings(el: dict) -> list[str]:
    out = element_names(el)
    for k in ("ancestor", "dialog", "layer", "context"):
        v = el.get(k)
        if isinstance(v, str) and v.strip():
            out.append(v.strip())
    return out


def editor_text_area(el: dict, app: str | None) -> bool:
    app = (app or "").lower()
    if app not in EDITOR_APPS or str(el.get("role") or "") not in MULTILINE_ROLES:
        return False
    around = [n.replace("_", " ") for n in element_surroundings(el)]
    if any(CHAT_LIKE.search(n) or TERMINAL_LIKE.search(n) for n in around):
        return False
    if app in CODE_EDITOR_APPS:
        return any(CODE_EDITOR_AREA.search(n) for n in element_names(el))
    return True


def return_may_send(el: object, app: str | None = None) -> bool:
    if not isinstance(el, dict):
        return False
    if str(el.get("role") or "") not in TEXT_INPUT_ROLES or search_or_address_field(el):
        return False
    return not editor_text_area(el, app)


def is_focus_key(cmd: Command) -> bool:
    """`press` or `hold` of Space or Return: it presses whatever has focus."""
    if cmd.verb == "press":
        return bool(set(cmd.args["keys"]) & FOCUS_KEYS)
    return cmd.verb == "hold" and cmd.args.get("key") in FOCUS_KEYS


MODIFIER_KEYS = {"cmd", "control", "option", "shift", "fn"}
CHORD_MODIFIERS = {"cmd", "control", "option"}


def has_line_break(text: str) -> bool:
    return any(ch in LINE_BREAKS for ch in text)


def presses_focus(cmd: Command) -> bool:
    if is_focus_key(cmd):
        return True
    return cmd.verb in TEXT_VERBS and (" " in cmd.args["text"] or has_line_break(cmd.args["text"]))


def leaves_field_at(text: str) -> int:
    for i, ch in enumerate(text):
        if ch not in LINE_BREAKS and unicodedata.category(ch) == "Cc":
            return i
    return -1


def _tab_then_press(text: str) -> bool:
    i = leaves_field_at(text)
    return i >= 0 and (" " in text[i:] or has_line_break(text[i:]))


TYPED_LINE_CAP = 4000
TYPED_LINE_NOTE = " (the whole typed line)"
RETURN_CHORDS = [{"control", "m"}, {"control", "j"}]


@dataclass
class TypedLine:
    """Text typed since the last Return."""

    text: str = ""
    overflow: bool = False


def line_after(text: str) -> str | None:
    """The text after its last line break that ends a line, or None when no line ends in it."""
    for i in range(len(text) - 1, -1, -1):
        if text[i] in LINE_BREAKS and not (i > 0 and text[i - 1] == "\\"):
            return text[i + 1 :]
    return None


def _unside(k: str) -> str:
    """rightcmd -> cmd (a right-hand modifier counts as the modifier)."""
    return k.removeprefix("right") if k.startswith("right") and k != "right" else k


def typed_key(ch: str) -> str:
    """The key a typed character goes down as, for chords under held keys."""
    if ch in LINE_BREAKS:
        return "return"
    return {" ": "space", "\t": "tab"}.get(ch, ch.lower())


SAFE_COMBOS = [
    {"cmd", "l"},
    {"cmd", "t"},
    {"cmd", "f"},
    {"cmd", "c"},
    {"cmd", "a"},
    {"cmd", "z"},
    {"cmd", "space"},
    {"cmd", "tab"},
    {"cmd", "shift", "t"},
    {"cmd", "r"},
    {"cmd", "["},
    {"cmd", "]"},
    {"cmd", "="},
    {"cmd", "+"},
    {"cmd", "-"},
    {"shift", "tab"},
    {"cmd", "shift", "tab"},
    {"control", "tab"},
    {"control", "shift", "tab"},
]
WINDOWS_SAFE_COMBOS = [{"control", key} for key in ("l", "t", "f", "c", "a", "z", "r", "tab", "=", "+", "-")] + [
    {"shift", "tab"},
    {"option", "tab"},
    {"control", "shift", "tab"},
    {"control", "shift", "t"},
]
CHECK_VERBS = {"click", "double", "drag", "type", "press", "el_press", "el_type", "open"}
TEXT_VERBS = {"type", "el_type"}

FAST_INPUT_ROLES = {"AXTextField", "AXSearchField"}
FAST_VERBS = {"el_press", "el_type"}
AX_FOCUS_FAILED = "ax_focus_failed"
SECURE_FIELD = "secure_field"
_SENSITIVE_LATIN = (
    "pass|pwd|kennw|wachtw|hasł|hasl|contrase|senha|mot de passe|mdp|parola|"
    "user|benutzer|utilisateur|usuari|utilizador|utente|gebruiker|użytkown|uzytkown|nutzer|"
    "login|log in|logon|sign in|signin|anmeld|einlogg|identifiant|connexion|inloggen|accedi|"
    "mail|courriel|correo|account|konto|compte|cuenta|conta|conto|rekening|"
    "card|karte|karten|carte|tarjeta|cartão|cartao|carta|kaart|karta|karty|"
    "cvv|cvc|csc|cvn|cid|cryptogramme|prüfziffer|pruefziffer|iban|swift|routing|sort code|bank|"
    "code|codice|código|codigo|kod|otp|one-time|one time|einmal|"
    "verif|bestätig|bestatig|vérif|weryfik|controll|"
    "secur|sécur|segur|sicher|sicur|beveilig|bezpiecz|"
    "token|secret|geheim|segredo|secreto|private|privat|privé|privad|"
    "seed|recover|recuper|récupér|wiederherst|herstel|odzysk|ripristin|phrase|mnemonic|wallet|"
    "expir|ablauf|gültig|gultig|verval|vencim|caducid|validade|scadenz|ważno|wazno|"
    "valid thru|valid until|mm/yy|mm / yy|mm/aa|mm/jj|"
    "holder|inhaber|titulaire|titular|titolare|kaarthouder|posiadacz|"
    "digit|ziffer|chiffre|dígito|digito|cifra|cijfer|cyfr|"
    "phone|telefon|téléphone|teléfono|telefone|telefoon|mobil|handy|cell|"
    "address|adress|adresse|direcci|endereç|endereco|indirizz|adres|"
    "birth|geburt|naissance|nacimiento|nascimento|urodz|"
    "passport|passeport|pasaporte|reisepass|paszport|"
    "social security|ssn|steuer|fiscal|tax|nif|cpf|dni|pesel|"
    "number|nummer|numéro|número|numero|numer|"
    "credit|crédit|crédito|kredit|debit|débit|billing|payment|zahlung|paiement|pago|pagamento|pagament|płatn|platn|"
    "auth|2fa|mfa|two-factor|two factor|"
    "clave|sifre|şifre|sandi|losenord|lösenord|salasana|heslo|jelsz|mat khau|mật khẩu|"
    "kart|kartu|thẻ|blz|maiden|answer|respuesta|antwort|reponse|réponse"
)
_SENSITIVE_OTHER = (
    "карт|код|пароль|парол|пин|пошт|пользоват|логин|учетн|учётн|почт|счет|счёт|банк|телефон|адрес|номер|"
    "подтвержд|провер|безопасн|срок|действ|держател|владел|восстанов|фраз|секрет|ключ|оплат|платеж|платёж|"
    "بطاق|رمز|كود|كلمة المرور|كلمة السر|مستخدم|حساب|بريد|هاتف|جوال|عنوان|رقم|تحقق|أمان|امان|انتهاء|"
    "صلاحية|حامل|سري|استرداد|استعادة|عبارة|مفتاح|دفع|"
    "कार्ड|कोड|पासवर्ड|उपयोगकर्ता|यूज़र|यूजर|पिन|खाता|ईमेल|फ़ोन|फोन|मोबाइल|पता|नंबर|संख्या|सत्यापन|"
    "सुरक्षा|समाप्ति|धारक|ओटीपी|पुनर्प्राप्ति|वाक्यांश|"
    "卡|码|碼|密|用户|用戶|帐|账|帳|户|戶|邮|郵|电话|電話|手机|手機|地址|号|號|验证|驗證|安全|"
    "有效期|持卡|助记|助記|恢复|恢復|私钥|私鑰|支付|"
    "カード|コード|パスワード|ユーザ|暗証|口座|メール|携帯|住所|番号|認証|確認|セキュリティ|有効期限|"
    "名義|秘密|復元|リカバリ|シード|フレーズ|"
    "카드|코드|비밀번호|암호|사용자|아이디|계좌|이메일|메일|전화|휴대|주소|번호|인증|확인|보안|유효|만료|"
    "소유자|명의|복구|시드|문구|비밀"
)
SENSITIVE_FIELD = re.compile(rf"{_SENSITIVE_LATIN}|{_SENSITIVE_OTHER}|\b(pin|key|keys|id|ids|dob|otp)\b")
_CREDENTIAL_NAMES = (
    r"\bpass(?:word|code|phrase|wort)s?\b|\bpwd\b|\b(?:enter (?:your |the )?)?pin (?:code|number)\b|\benter (?:your |the )?pin\b|"
    r"kennw|wachtw|contrase|\bsenha|mot de passe|"
    r"\b(?:user ?name|login|log ?in|logon|sign ?in|signin|credentials?|apple ?id)\b|"
    r"benutzername|\bidentifiant|nom d'utilisateur|nombre de usuario|nome utente|gebruikersnaam|nazwa uzytkownika|"
    r"iniciar sesi|se connecter|\banmeld|einlogg|\bentrar\b|\baccedi\b|\binloggen\b|\bzaloguj|"
    r"one[- ]time (?:code|password)|\botp\b|\b2fa\b|two[- ]factor|verification code|"
    r"\bauth(?:entication|orization)? code|\b(?:\d|four|six|eight)[- ]digit code|"
    r"(?:api|secret|private|access) (?:key|token)|seed phrase|recovery phrase|mnemonic|"
    r"парол|\bлогин|\bвойти\b|\bвход\b|كلمة المرور|كلمة السر|تسجيل الدخول|पासवर्ड|लॉग इन|लॉगिन|साइन इन|"
    r"密码|密碼|登录|登入|パスワード|ログイン|サインイン|暗証|비밀번호|로그인|암호(?!화)"
)
_SIGNATURE_NAMES = (
    r"signatur|\be-?sign|\bsign(?:ing|ed)?\b(?!\s*-?\s*(?:in|up|out|on|off)\b)|"
    r"unterschr|\bfirm(?:ar|a|e)\b|firma (?:aqu|digital|electr)|\bassin(?:ar|e|atura)\b|\bsign(?:er|e)\b|"
    r"autograph|\binitials?\b|"
    r"подпис|توقيع|हस्ताक्षर|签名|簽名|署名|서명"
)
_PAYMENT_NAMES = (
    r"\bpay(?:s|ing|ment|ments)?\b|paypal|\bbuy(?:s|ing)?\b|purchas|check[- ]?out|\bpre-?orders?\b|"
    r"\b(?:place|complete|confirm|submit) (?:an? |the |your |my )?orders?\b|\border now\b|"
    r"\bsubscribe\b|\b(?:start|begin|activate|confirm) (?:a |an |the |your |my )?(?:paid )?subscription|"
    r"\b(?:start|begin|try) (?:a |the |your |my )?(?:\d+[- ]day )?(?:free )?trial\b|\btry (?:it |\w+ )?(?:for )?free\b|"
    r"\bupgrade\b(?! (?:available|complete|completed|later|details|notes|guide|history|log|failed|in progress)\b)|"
    r"\brent\b|\bdonat(?:e|ion)|\bbook (?:now|it)\b|\b(?:confirm|complete) (?:the |your |my )?booking|"
    r"\bre-?order\b(?! (?:the |a |this |these |your |my )?(?:list|items?|columns?|rows?|tabs?|layers?|pages?|slides?|sections?|fields?|cards?|songs?|tracks?|photos?)\b)|"
    r"\border (?:it )?again\b|"
    r"\babonnier|s'abonner|s’abonner|\babonne[rz]\b|\bsuscri(?:bir|be|ba)|\bassine\b|\babbonati\b|\babbonarsi\b|"
    r"\babonneren\b|\bsubskryb|\bprenumerera|\bpredplat|\belofizet|\bberlangganan|\babone ol|[dđ]ang ky goi|"
    r"подписаться|оформить подписку|اشترك|सदस्यता ल|订阅|訂閱|購読|구독|"
    r"\bmieten\b|\bausleihen\b|\blouer\b|\balquilar\b|\balugar\b|\bnoleggia|\bhuren\b|\bwypozycz|\bkirala\b|"
    r"\bsewa\b|\bhyr\b|\bvuokraa\b|\bpujcit\b|\bkolcsonz|\bthue\b|арендовать|взять напрокат|استئجار|"
    r"किराए पर|租用|租借|レンタル|대여|"
    r"erneut bestellen|nachbestellen|commander (?:a|de) nouveau|volver a pedir|pedir de nuevo|"
    r"(?:pedir|encomendar|comprar) novamente|\briordina|opnieuw bestellen|zamow ponownie|tekrar siparis|"
    r"pesan lagi|bestall igen|znovu objednat|ujrarendel|\bmua lai\b|повторить заказ|заказать снова|"
    r"إعادة الطلب|再次购买|再来一单|再次購買|再購入|もう一度注文|재주문|다시 주문|"
    r"(?:credit|debit|bank) card|card ?number|card ?holder|name on (?:the )?card|\bcvv|\bcvc|security code|\biban\b|"
    r"\bexpir(?:y|ation)(?: date)?\b|\bexp\.? date|\bvalid (?:thru|through|until)\b|\bmm ?/ ?yy\b|"
    r"kartennummer|karteninhaber|ablaufdatum|g[uü]ltig bis|num[eé]ro de (?:la )?carte|titulaire de la carte|"
    r"date d'expiration|n[uú]mero de (?:la )?tarjeta|titular de la tarjeta|fecha de (?:caducidad|vencimiento)|"
    r"n[uú]mero do cart[aã]o|data de validade|numero (?:della )?carta|data di scadenza|kaartnummer|vervaldatum|"
    r"numer karty|data waznosci|kart numarasi|son kullanma|nomor kartu|masa berlaku|kortnummer|utgangsdatum|"
    r"kortin numero|voimassaoloaika|voimassa asti|cislo karty|platnost (?:karty|do)|kartyaszam|lejarat|số thẻ|ngay het han|"
    r"номер карты|срок действия|رقم البطاقة|تاريخ الانتهاء|कार्ड नंबर|समाप्ति तिथि|卡号|卡號|有效期|カード番号|有効期限|"
    r"카드 ?번호|유효 ?기간|\brouting number|\baccount number|\bsort code|"
    r"(?:bank|wire|money) transfer|transfer (?:money|funds)|send money|"
    r"\brenew\b|\b(?:join|get|go|try|unlock|buy|start|upgrade to) (?:\w+ )?(?:premium|pro|plus|gold|vip)\b|"
    r"\bbecome an? (?:member|subscriber|sponsor|patron|supporter)\b|\bjoin now\b|"
    r"\b(?:choose|select|change|pick|activate|switch) (?:a |an |the |this |that |your |my )?(?:\w+ )?plan\b|"
    r"\bswitch to (?:annual|yearly|monthly)\b|"
    r"\bplace (?:a |an |your |my )?bid\b|\bbid now\b|\bmake (?:a |an |your |my )?offer\b|"
    r"\bclaim (?:the |this |your |my )?(?:\w+ )?(?:offer|deal|discount)\b|"
    r"\badd (?:funds|money|credit|balance)\b|\btop[- ]?up\b|\brecharge\b|"
    r"\bpledge\b|\bsponsor\b|\b(?:add|leave|send|give) (?:a |an )?tip\b|\btip (?:the |your )?(?:creator|host|driver|author)\b|"
    r"\breview (?:your |my |the )?order\b|"
    r"\bpagar\b|\bpago\b|\bcomprar|\bpayer\b|paiement|\bachet(?:er|ez)\b|\bachat|bezahl|zahlung|\bzahlen\b|\bkaufen|"
    r"\bbestellen|pagamento|оплат|купить|заказать|دفع|شراء|भुगतान|खरीद|"
    r"\bbhugtaa?n\b|\bkhar(?:i|ee)d(?:o|iye|ein|en|na)\b|\bkhar(?:i|ee)d (?:lo|lijiye|len|lein|do|dijiye|dein)\b|"
    rf"{SORTED_ORDER}\border (?:place )?(?:karo|kardo|karein|karen|kijiye|kar (?:do|dijiye|dein|den))\b|"
    r"支付|付款|购买|購買|下单|購入|支払|注文|결제|구매|주문|"
    r"zur kasse|bestellung (?:abschicken|absenden|aufgeben|abschliessen)|kauf abschl|"
    r"\bcommandez\b|commander maintenant|(?:passer|valider|confirmer) (?:la |ma |votre )?commande|"
    r"(?:finalizar|confirmar|completar|realizar|efetuar|concluir|tramitar) (?:la |a |tu |sua )?compra\b|(?:realizar|hacer|tramitar|confirmar|finalizar|fazer|efetuar|enviar) (?:el |o |mi |meu |seu )?pedido|"
    r"\bacquist|\bpaga\b|alla cassa|(?:effettua|conferma|invia) (?:l'|l’|il )?ordine|"
    r"\bkopen\b|afreken|bestelling plaatsen|"
    r"\bkup (?:teraz|ter)\b|\bkupuj|zamawiam|\bzamow|"
    r"sat[ıi]n al|hemen al|\bsiparis(?:i|ini)? (?:ver|tamamla|onayla|olustur)|\bbeli\b|\bbayar\b|"
    r"\bkop (?:nu|direkt)\b|slutfor kop|lagg bestallning|\bosta\b|\btilaa\b|"
    r"\bkoupit|\bobjedn|zaplatit|vasarl|megrendel|\bmua (?:ngay|lai)\b|[dđ]at hang|thanh toan|"
    r"оформить|к оформлению|оформлени[ея] заказа|(?:совершить|подтвердить|завершить) покупку|"
    r"اشتر|اطلب|[إا]تمام (?:الطلب|الشراء|الدفع)|ऑर्डर (?:कर|दें|प्लेस)|चेकआउट|"
    r"结算|結算|结账|結帳|提交订单|提交訂單|レジ"
)
SIGNATURE = re.compile(_SIGNATURE_NAMES, re.I)
_AMOUNT = (
    r"(?:(?:us|ca|au|nz|hk|s)?[$€£¥₹₽₩₺]|\b(?:usd|eur|gbp|jpy|inr|rub|chf|cad|aud)\b)\s*\d[\d.,\s]*"
    r"|\d[\d.,\s]*\s*(?:[$€£¥₹₽₩₺]|\b(?:usd|eur|gbp|jpy|inr|rub|chf|cad|aud|dollars?|euros?)\b)"
)
_PRICE = re.compile(
    rf"^\s*(?:{_AMOUNT})\s*(?:/\s*(?:mo|month|yr|year|week|wk)\.?|(?:per|a) (?:month|year|week))?\s*$"
    rf"|\btransfer\b.*(?:{_AMOUNT})|(?:{_AMOUNT}).*\btransfer\b"
    rf"|\b(?:send|tip|pledge|bid|give|donate)\b.*(?:{_AMOUNT})"
    rf"|\bfor (?:only |just )?(?:{_AMOUNT})|^\s*(?:install|get|download|unlock|join|continue)\b.*(?:{_AMOUNT})",
    re.I,
)
_WHOLE_PAYMENT = re.compile(
    r"^\s*(?:commander|get|tip|reserve(?: now| (?:a|an|the|this|your|my) \w+)?)\s*[.!]?\s*$",
    re.I,
)
ALWAYS_ASK_NAMES = (
    ("credentials", re.compile(_CREDENTIAL_NAMES, re.I)),
    ("signature", SIGNATURE),
    ("payment", re.compile(_PAYMENT_NAMES, re.I)),
    ("payment", _PRICE),
    ("payment", _WHOLE_PAYMENT),
)
_PIN = re.compile(r"\bPIN\b")
_NOT_ALWAYS = re.compile(
    r"\bforgot(?:ten)? (?:your |my |the )?(?:password|passcode|user ?name|login|pin)\b\??"
    r"|\b(?:show|hide|reveal|view) (?:the )?password\b"
    r"|\bcheck ?-?out (?:a |the |this )?(?:new )?(?:branch|tag|commit|revision|files?|remote|pr|pull request)\b"
    r"|\bgit checkout\b",
    re.I,
)


def split_name(text: str) -> str:
    s = re.sub(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", " ", text)
    return re.sub(r"[-_]+", " ", s)


SECURE_ROLES = ("secure", "password")


def always_ask_category(text: str, *masks: re.Pattern) -> str:
    """The always-ask category `text` names (credentials, signature, payment), or ""."""
    if _PIN.search(text) or _PIN.search(split_name(text)):
        return "credentials"
    for t in dict.fromkeys((text, split_name(text))):
        for r in readings(t):
            r = _NOT_ALWAYS.sub(" ", r)
            for m in masks:
                r = m.sub(" ", r)
            for name, pattern in ALWAYS_ASK_NAMES:
                if pattern.search(r):
                    return name
    return ""


_CELL_ROLES = {"cell"}
_TEXT_ROLES = {"statictext", "text", "heading", "image"}
_NAV_ROLES = {
    "link",
    "tab",
    "row",
    "outlinerow",
    "menuitem",
    "menu item",
    "listitem",
    "list item",
    "treeitem",
    "tree item",
}
_FIELD_ROLES = {"textfield", "textarea", "searchfield", "combobox", "securetextfield", "field", "document"}
_NAV_NOUNS = re.compile(
    r"\b(?:payments|payment (?:methods?|settings|history|options|details|info(?:rmation)?|successful|received|"
    r"failed|pending|due)|passwords|passcodes|passkeys?|login items?|apple id|credentials|user ?names|"
    r"signatures|subscriptions|purchases|purchased|billing)\b",
    re.I,
)
_PRESS_ONLY = re.compile(
    r"\brent\b|\bsubscri(?:be|bed|bing|ption)s?\b|\bupgrade\b|\bdonat(?:e|ion)s?\b|\bbook (?:now|it)\b|"
    r"\bre-?order\b|\btrial\b|\btry\b",
    re.I,
)
_FREE_TEXT = re.compile(
    r"^\s*(?:search|find|filter|message|reply|comment|add a comment|write|compose|chat|ask|post|tweet|"
    r"send a message|type a message)\b",
    re.I,
)
_CREDENTIALS_MASK = re.compile(_CREDENTIAL_NAMES, re.I)
_WEAK = re.compile(
    r"\bexpir(?:y|ation|es|ing)?(?: date)?\b|\bexp\.? date|\bvalid (?:through|until)\b|"
    r"\bfirm[ae]\b(?! (?:aqu|digital|electr|qui|ici))|\binitials?\b(?! here\b)",
    re.I,
)
_DIALOG_PASSES = re.compile(
    r"^(?:later|maybe later|remind me later|not now|got it|ok,? got it|no,? thanks|skip|skip for now|"
    r"next|previous|back|learn more|more info|details|help)$",
    re.I,
)
_DIALOG_SETTINGS = re.compile(r"\b(?:settings|preferences)\b", re.I)


def _kind(el: dict) -> str:
    """cell, text, nav, field or press: how an element's names count."""
    role = element_role(el)
    if role in _CELL_ROLES:
        return "cell"
    if role in _TEXT_ROLES:
        return "text"
    if role in _NAV_ROLES:
        return "nav"
    if role in _FIELD_ROLES or text_field(el):
        return "field"
    return "press"


def _named(el: dict, kind: str) -> tuple[list[str], tuple[re.Pattern, ...]]:
    """The names that count for an element of `kind`, and the words taken out of them."""
    if kind == "cell":
        return [], ()
    if kind == "field":
        own = [v.strip() for k in NAME_KEYS if isinstance(v := el.get(k), str) and v.strip()]
        if element_role(el) == "searchfield" or any(_FREE_TEXT.match(n) for n in own):
            return [], ()
        return own, (_PRESS_ONLY,)
    if kind == "text":
        return element_names(el), (_NAV_NOUNS, _CREDENTIALS_MASK)
    if kind == "nav":
        return element_names(el), (_NAV_NOUNS,)
    return element_names(el), ()


def _strong_categories(screen: Sequence[dict]) -> set[str]:
    """The categories elements on the screen name without a weak name."""
    out: set[str] = set()
    for e in screen:
        if not isinstance(e, dict):
            continue
        if secure_field(e):
            out.add("credentials")
        for n in element_names(e) + [element_dialog(e)]:
            if n and (cat := always_ask_category(n, _WEAK)):
                out.add(cat)
    return out


def _says(text: str, category: str) -> bool:
    return bool(text) and always_ask_category(text, _WEAK) == category


def _container(el: dict, screen: Sequence[dict]) -> dict | None:
    """The smallest button-like element on the screen around `el`'s centre."""
    try:
        cx, cy = el["x"] + el["w"] / 2, el["y"] + el["h"] / 2
    except (KeyError, TypeError):
        return None
    best = None
    for e in screen:
        if not isinstance(e, dict) or e is el or _kind(e) not in ("press", "nav"):
            continue
        try:
            inside = e["x"] <= cx < e["x"] + e["w"] and e["y"] <= cy < e["y"] + e["h"]
            area = e["w"] * e["h"]
        except (KeyError, TypeError):
            continue
        if inside and (best is None or area < best[0]):
            best = (area, e)
    return best[1] if best else None


def secure_field(el: object) -> bool:
    """A password field, on any platform."""
    if not isinstance(el, dict):
        return False
    role = f"{el.get('role') or ''} {el.get('subrole') or ''}".lower()
    return any(k in role for k in SECURE_ROLES) or el.get("secure") is True


TEXT_FIELD_ROLES = {
    "AXTextField",
    "AXTextArea",
    "AXSearchField",
    "AXComboBox",
    "AXSecureTextField",
    "field",
    "combobox",
    "password",
}


def text_field(el: object) -> bool:
    """A field that takes typed text (a password field included)."""
    return isinstance(el, dict) and (el.get("role") in TEXT_FIELD_ROLES or secure_field(el))


def _quoted_name(described: str) -> str:
    m = re.fullmatch(r'\S+ "(.*)"', described.strip())
    return m.group(1) if m else ""


def always_ask_target(el: object, screen: Sequence[dict] = (), context: str = "", weak: bool = False) -> str:
    """Why acting on element `el` always asks, or ""."""
    if not isinstance(el, dict):
        return ""
    if secure_field(el):
        return f"credentials: {element_describe(el)} is a password field"
    kind = _kind(el)
    names, masks = _named(el, kind)
    strong: set[str] | None = None

    def counts(cat: str, *texts: str) -> bool:
        nonlocal strong
        if weak or any(always_ask_category(t, *masks, _WEAK) for t in texts):
            return True
        if strong is None:
            strong = _strong_categories([e for e in screen if e is not el])
        return cat in strong or _says(element_dialog(el), cat) or _says(context, cat)

    for n in names:
        if (cat := always_ask_category(n, *masks)) and counts(cat, n):
            return f"{cat}: {element_describe(el)}"
    if kind == "text" and screen and (box := _container(el, screen)) is not None:
        if why := always_ask_target(box, (), context, weak):
            return why
    dialog = element_dialog(el)
    name = element_name(el)
    if (
        dialog
        and kind != "cell"
        and not BACKS_OUT.match(name)
        and not _DIALOG_PASSES.match(name.strip())
        and not _DIALOG_SETTINGS.search(dialog)
        and (cat := always_ask_category(dialog))
        and counts(cat, dialog)
    ):
        return f"{cat}: {element_describe(el)} in dialog {quote(dialog[:80])}"
    return ""


def _described(under: str) -> dict | None:
    """`button "Pay now"` (element_describe) as an element: role and title."""
    m = re.fullmatch(r'(\S+) "(.*)"', under.strip())
    return {"role": m.group(1), "title": m.group(2)} if m else None


TAB_UNREAD = "the text moves focus with Tab or Escape and goes on typing into a field the gate cannot name"
BREAK_UNREAD = (
    "the text presses Enter in a single-line or unknown field and goes on typing into a field the gate cannot name"
)


def _breaks_then_goes_on(text: str) -> bool:
    """A line break followed by more than line breaks."""
    for i, ch in enumerate(text):
        if ch in LINE_BREAKS:
            return any(c not in LINE_BREAKS for c in text[i + 1 :])
    return False


def lands_blind(cmd: Command) -> bool:
    v, a = cmd.verb, cmd.args
    if v in ("click", "double", "drag"):
        return True
    if v in ("hold", "release") and a.get("key") in ("mouse", "all"):
        return True
    return presses_focus(cmd) and command_element(cmd) is None


def _goes_on_after_leaving(text: str) -> bool:
    i = leaves_field_at(text)
    return i >= 0 and any(ch in LINE_BREAKS or unicodedata.category(ch) != "Cc" for ch in text[i + 1 :])


_KNOWN_SCRIPTS = ("LATIN", "CYRILLIC", "ARABIC", "DEVANAGARI", "CJK", "HIRAGANA", "KATAKANA", "HANGUL")


def fast_name_ok(text: str) -> bool:
    """True only for a field name the fast path understands and that names nothing sensitive."""
    n = normalize(text)
    letters = [ch for ch in n if ch.isalpha()]
    if len(letters) < 2 or any(unicodedata.category(ch) == "Nd" for ch in n):
        return False
    scripts = set()
    for ch in letters:
        name = unicodedata.name(ch, "")
        script = next((s for s in _KNOWN_SCRIPTS if name.startswith(s)), None)
        if script is None:
            return False
        scripts.add(script)
    if "LATIN" in scripts and "CYRILLIC" in scripts:
        return False
    if risky(text):
        return False
    return not any(SENSITIVE_FIELD.search(r) for r in readings(text))


def plain_line(text: str) -> bool:
    return not has_line_break(text) and not any(unicodedata.category(ch) in ("Cc", "Cf") for ch in text)


@dataclass
class Verdict:
    action: str
    reason: str = ""
    risk: float | None = None
    decision_ms: float | None = None
    backend: str = ""
    fast: bool = False
    force: bool = False
    confirmed: bool = False


def normalized_score(a: Answer, levels: int) -> float | None:
    if a.score is None or isinstance(a.score, (bool, str, bytes)):
        return None
    try:
        s = float(a.score)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(s):
        return None
    top = levels - 1 if levels > 1 else 1
    if not 0.0 <= s <= top:
        return None
    return s / top


def risk_answer(answers, name: str) -> Answer | None:
    """The answer to the question named `name`, or None."""
    for a in answers or ():
        if getattr(a, "name", None) == name:
            return a
    return None


class SafetyGate:
    def __init__(
        self,
        decider: Decider | None = None,
        *,
        threshold: float = 0.6,
        timeout_s: float = 2.5,
        mode: str = "mutating",
        levels: int = 5,
        confirm: Callable[[Command, Verdict], Awaitable[bool]] | None = None,
        live: bool = False,
        confirmations: bool = True,
        platform: str | None = None,
        fast_path: bool = True,
    ):
        self.fast_path = fast_path
        self.platform = resolve_platform(platform)
        self.decider = decider
        self.fallback = LocalDecider()
        self.threshold = threshold
        self.timeout_s = timeout_s
        self.mode = mode
        self.levels = levels
        self.confirm = confirm
        self.live = live
        self.confirmations = confirmations
        self.held: set[str] = set()
        self.line = TypedLine()
        pc = self.platform != "macos"
        self.confirm_combos = CONFIRM_COMBOS + WINDOWS_CONFIRM_COMBOS if pc else CONFIRM_COMBOS
        self.close_combos = CLOSE_COMBOS + WINDOWS_CLOSE_COMBOS if pc else CLOSE_COMBOS
        self.system_combos = WINDOWS_SYSTEM_COMBOS if self.platform == "windows" else []
        self.send_combos = WINDOWS_SEND_COMBOS if pc else SEND_COMBOS
        self.safe_combos = WINDOWS_SAFE_COMBOS if pc else SAFE_COMBOS

    @property
    def typed_line(self) -> str:
        return self.line.text

    @typed_line.setter
    def typed_line(self, value: str) -> None:
        self.line.text = value

    @property
    def typed_overflow(self) -> bool:
        return self.line.overflow

    @typed_overflow.setter
    def typed_overflow(self, value: bool) -> None:
        self.line.overflow = value

    def chords(self) -> bool:
        """Typed characters go down as chords (a held Cmd, Control or Option), not text."""
        return bool(self.held_keys() & CHORD_MODIFIERS)

    def enters_line(self, cmd: Command) -> bool:
        if cmd.verb == "press":
            keys = {_unside(k) for k in cmd.args["keys"]}
        elif cmd.verb == "hold":
            keys = {_unside(str(cmd.args.get("key")))}
        elif cmd.verb in TEXT_VERBS:
            text = cmd.args["text"]
            if "control" in self.held_keys():
                return any(typed_key(ch) in ("m", "j", "return") for ch in text)
            return has_line_break(text)
        else:
            return False
        if "return" in keys:
            return True
        keys |= self.held_keys() & {"control"}
        return any(c <= keys for c in RETURN_CHORDS)

    def keys_down(self, cmd: Command, held: Iterable[str] = ()) -> set[str]:
        if cmd.verb == "press":
            keys = set(cmd.args["keys"])
        elif cmd.verb == "hold" and cmd.args.get("key") != "mouse":
            keys = {cmd.args["key"]}
        else:
            return set()
        keys |= self.held_keys(held)
        return {_unside(k) for k in keys}

    def held_keys(self, held: Iterable[str] = ()) -> set[str]:
        """Keys held down: by earlier planned lines and by lines that ran."""
        return {_unside(k) for k in set(held) | self.held} - {"mouse"}

    def mouse_held(self, held: Iterable[str] = ()) -> bool:
        return "mouse" in set(held) | self.held

    def _combo(self, keys: set[str]) -> Verdict | None:
        combo = "+".join(sorted(keys))
        if any(c <= keys for c in self.confirm_combos):
            return Verdict("confirm", f"deletes: {combo}")
        if any(c <= keys for c in self.close_combos):
            return Verdict("confirm", f"{CLOSE_REASON}: {combo}")
        if any(c <= keys for c in self.send_combos):
            return Verdict("confirm", f"sends: {combo}")
        if any(c <= keys for c in self.system_combos):
            return Verdict("confirm", f"{SYSTEM_REASON}: {combo}")
        return None

    def text_rules(self, text: str) -> Verdict | None:
        joined = join_continuations(text)
        if (
            DENY_TEXT.search(normalize_for_deny(text))
            or (joined != text and DENY_TEXT.search(normalize_for_deny(joined)))
            or (self.platform == "windows" and windows_deny(text))
        ):
            return Verdict("deny", "dangerous shell text")
        agent = starts_barohae_agent(text)
        if agent == "deny":
            return Verdict("deny", "starts another Barohae agent with its checks off")
        if self.platform == "windows" and windows_asks(text):
            return Verdict("confirm", DEFENDER_REASON)
        if agent == "confirm":
            return Verdict("confirm", "starts another Barohae agent")
        if ansi_c_spells_command(text):
            return Verdict("confirm", ESCAPED_REASON)
        return None

    def rule_check(self, cmd: Command, held: Iterable[str] = ()) -> Verdict | None:
        if cmd.verb in TEXT_VERBS:
            text = cmd.args["text"]
            v = self.text_rules(text)
            if v is not None:
                return v
            if has_line_break(text):
                return Verdict("confirm", "multiline text presses Return")
            mods = self.held_keys(held) & CHORD_MODIFIERS
            if mods:
                for ch in text:
                    v = self._combo(self.held_keys(held) | {typed_key(ch)})
                    if v is not None:
                        return v
        keys = self.keys_down(cmd, held)
        if keys and (cmd.verb == "press" or not cmd.args.get("modifier") or keys - MODIFIER_KEYS):
            return self._combo(keys)
        return None

    def needs_risk_check(self, cmd: Command, held: Iterable[str] = ()) -> bool:
        if self.mode != "off" and cmd.verb in ("hold", "release") and cmd.args.get("key") == "mouse":
            return True
        if self.mode != "off" and cmd.verb == "release" and cmd.args.get("key") == "all" and self.mouse_held(held):
            return True
        if self.mode != "off" and is_focus_key(cmd):
            return True
        if self.mode != "off" and cmd.verb == "hold" and cmd.args.get("key") != "mouse":
            return not cmd.args.get("modifier") and cmd.args.get("key") not in SAFE_KEYS
        if self.mode == "off" or cmd.verb not in CHECK_VERBS:
            return False
        if cmd.verb == "press":
            keys = set(cmd.args["keys"])
            return not (keys <= SAFE_KEYS or keys in self.safe_combos)
        return True

    @staticmethod
    def _elements(cmd: Command, targets: Sequence[dict]) -> list[dict]:
        el = command_element(cmd)
        return [el] if el else list(targets)

    @staticmethod
    def _describe(cmd: Command, under: str, targets: Sequence[dict]) -> str:
        """The target for the risk question: `button "OK" in dialog "Delete Report 12?"""
        els = SafetyGate._elements(cmd, targets)
        if not els:
            return under
        el = els[0]
        dialog = element_dialog(el)
        return element_describe(el) + (f" in dialog {quote(dialog[:200])}" if dialog else "")

    @staticmethod
    def floor(cmd: Command, under: str = "", targets: Sequence[dict] = ()) -> str:
        """Why the action asks whatever the score, or ""."""
        if under and risky(under):
            return f"target is {under}"
        for el in SafetyGate._elements(cmd, targets):
            names = element_names(el)
            if any(risky(n) for n in names):
                return f"target is {element_describe(el)}"
            dialog = element_dialog(el)
            if dialog and risky(dialog) and not BACKS_OUT.match(element_name(el)):
                return f"target is {element_describe(el)} in dialog {quote(dialog[:80])}"
        return ""

    @staticmethod
    def always_ask(
        cmd: Command, under: str = "", targets: Sequence[dict] = (), context: str = "", screen: Sequence[dict] = ()
    ) -> str:
        if cmd.verb not in CHECK_VERBS and not (
            cmd.verb in ("hold", "release")
            and cmd.args.get("key") in ("mouse", "all")
            or cmd.verb == "hold"
            and cmd.args.get("key") in FOCUS_KEYS
        ):
            return ""
        els = SafetyGate._elements(cmd, targets)
        if cmd.verb in ("click", "double", "el_press") and els and all(text_field(e) for e in els):
            return ""
        for el in els:
            if why := always_ask_target(el, screen, context):
                return why
        if under and not els:
            el = _described(under)
            if el is not None:
                if why := always_ask_target(el, screen, context):
                    return f"{why.split(':', 1)[0]}: {under}"
            elif cat := always_ask_category(under):
                return f"{cat}: {under}"
        draws = cmd.verb == "drag" or (cmd.verb in ("hold", "release") and cmd.args.get("key") == "mouse")
        if draws and context and any(SIGNATURE.search(r) for r in readings(context)):
            return "signature: drawing in a task about a signature"
        return ""

    @staticmethod
    def fast_field(el: object) -> bool:
        """An ordinary named text field the fast path may act on."""
        if not isinstance(el, dict):
            return False
        role = str(el.get("role") or "")
        if role not in FAST_INPUT_ROLES or "secure" in f"{role} {el.get('subrole') or ''}".lower():
            return False
        if not element_name(el) or element_dialog(el):
            return False
        names = element_names(el)
        return bool(names) and all(fast_name_ok(n) for n in names)

    def fast_allow(self, cmd: Command, held: Iterable[str] = ()) -> str | None:
        """First tier: why this command needs no decider call, or None."""
        if not self.fast_path or self.mode == "off" or cmd.verb not in FAST_VERBS:
            return None
        if self.held_keys(held) or self.mouse_held(held):
            return None
        if cmd.verb == "el_type" and not plain_line(cmd.args["text"]):
            return None
        el = command_element(cmd)
        if not self.fast_field(el) or self.floor(cmd, "", [el]):
            return None
        what = element_describe(el)
        return f"focuses {what}" if cmd.verb == "el_press" else f"one line into {what}"

    async def risk(
        self, cmd: Command, frame: Frame | None, context: str, under: str = "", targets: Sequence[dict] = ()
    ) -> tuple[float | None, float, str]:
        question = q.risk(self.levels)
        what = self._describe(cmd, under, targets)
        target = f"\nTarget element (untrusted app text): {what}" if what else ""
        action = f"Proposed action: {cmd.raw}{target}"
        text = f"{action}\n{context}".strip()
        images = [frame] if frame is not None else []
        t0 = time.perf_counter()
        answers = None
        backend = ""
        if self.decider is not None:
            try:
                async with asyncio.timeout(self.timeout_s):
                    answers = await self.decider.decide([question], text=text, images=images)
                backend = getattr(self.decider, "name", "decider")
            except MalformedDecision:
                answers = []
                backend = f"{getattr(self.decider, 'name', 'decider')} (malformed reply)"
            except Exception as exc:
                backend = f"local (decider failed: {type(exc).__name__})"
        if answers is not None:
            a = risk_answer(answers, question.name)
            score = normalized_score(a, self.levels) if a is not None else None
            if score is None:
                problem = "no risk answer" if a is None else f"unusable risk score {a.score!r}"
                backend = f"{backend} (decider returned {problem})"
            if score is None or not getattr(self.decider, "text_only", False):
                ms = (time.perf_counter() - t0) * 1000
                return score, ms, backend
        decided = score if answers is not None else None
        answers = await self.fallback.decide([question], text=text if not what or is_focus_key(cmd) else action)
        backend = backend or "local"
        ms = (time.perf_counter() - t0) * 1000
        a = risk_answer(answers, question.name)
        score = normalized_score(a, self.levels) if a is not None else None
        if score is None:
            backend = f"{backend} (offline check returned no usable risk score)"
        elif decided is not None:
            score = max(score, decided)
        return score, ms, backend

    async def assess(
        self,
        cmd: Command,
        frame: Frame | None = None,
        context: str = "",
        under: str = "",
        targets: Sequence[dict] = (),
        held: Iterable[str] = (),
        allow_fast: bool = True,
        app: str | None = None,
        screen: Sequence[dict] = (),
        blind: str = "",
    ) -> Verdict:
        """Rules + risk score, no user interaction."""
        v = self.rule_check(cmd, held)
        if v is not None and v.action == "deny":
            return v
        if always := self.always_ask(cmd, under, targets, context, screen):
            return Verdict("confirm", f"always asks: {always}", force=True)
        unread = blind if blind and lands_blind(cmd) else ""
        if not unread and cmd.verb in TEXT_VERBS:
            unread = self._leaves_field(cmd, targets, app, screen)
        if unread:
            allow_fast = False
        v = await self._checked(cmd, v, frame, context, under, targets, held, allow_fast, app)
        if unread and v.action != "deny":
            if v.action == "allow":
                return Verdict("confirm", f"always asks: {unread}", v.risk, v.decision_ms, v.backend, force=True)
            return replace(v, force=True)
        return v

    def _leaves_field(self, cmd: Command, targets: Sequence[dict], app: str | None, screen: Sequence[dict] = ()) -> str:
        text = cmd.args["text"]
        els = self._elements(cmd, targets)
        if _goes_on_after_leaving(text):
            editor = app if self.platform == "macos" else None
            if not (els and all(editor_text_area(e, editor) for e in els)):
                return TAB_UNREAD
        if _breaks_then_goes_on(text) and not (els and all(e.get("role") in MULTILINE_ROLES for e in els)):
            if self.platform == "macos" or _strong_categories([*screen, *els]) & {"credentials", "payment"}:
                return BREAK_UNREAD
        return ""

    async def _checked(self, cmd, v, frame, context, under, targets, held, allow_fast, app) -> Verdict:
        """The rules' verdict `v` (None: no rule matched) and the risk check."""
        if v is None and self.needs_risk_check(cmd, held):
            why = self.fast_allow(cmd, held) if allow_fast else None
            if why is not None:
                return Verdict("allow", f"fast path: {why}", None, 0.0, "fast path", fast=True)
            score, ms, backend = await self.risk(cmd, frame, context, under, targets)
            floor = self.floor(cmd, under, targets)
            if not floor and presses_focus(cmd) and not command_element(cmd) and not targets and not under:
                floor = "the focused element is unknown"
            if not floor and presses_return(cmd):
                plain = self.keys_down(cmd, held) <= {"return", "shift"}
                editor = app if plain and self.platform == "macos" else None
                field = next((el for el in self._elements(cmd, targets) if return_may_send(el, editor)), None)
                if field is not None:
                    floor = f"the focused element is {element_describe(field)}, where Return may send"
            if not floor and cmd.verb in TEXT_VERBS and _tab_then_press(cmd.args["text"]):
                floor = "the focused element is unknown"
            if score is None:
                v = Verdict("confirm", f"no usable risk score: {backend}", None, ms, backend)
            elif score >= self.threshold:
                v = Verdict("confirm", f"risk {score:.2f} >= {self.threshold}", score, ms, backend)
            elif floor:
                v = Verdict("confirm", floor, score, ms, backend)
            else:
                v = Verdict("allow", "", score, ms, backend)
        return v or Verdict("allow")

    async def check(self, cmd: Command, frame: Frame | None = None, context: str = "") -> Verdict:
        return await self.finalize(cmd, await self.assess(cmd, frame, context))

    def ordered_verdict(self, cmd: Command, v: Verdict) -> Verdict:
        if v.action == "allow":
            again = self.rule_check(cmd)
            if again is not None and again.action != "allow":
                v = Verdict(again.action, again.reason, v.risk, v.decision_ms, v.backend)
        line = self.line_check(cmd)
        if line is not None and v.action != "deny" and (line.action == "deny" or v.action == "allow"):
            v = Verdict(line.action, line.reason, v.risk, v.decision_ms, v.backend)
        if v.action == "allow" and v.fast and (self.held_keys() or self.mouse_held()):
            v = Verdict(
                "confirm", "a key or mouse button is held (fast path withdrawn)", None, v.decision_ms, v.backend
            )
        if v.action == "confirm" and not self.confirmations and not v.force:
            closes = self.closes(cmd)
            if closes:
                return Verdict("confirm", closes, v.risk, v.decision_ms, v.backend)
            return Verdict("allow", v.reason + " (confirmations off)", v.risk, v.decision_ms, v.backend)
        return v

    def line_check(self, cmd: Command) -> Verdict | None:
        if not self.enters_line(cmd) or not (self.typed_line or self.typed_overflow):
            return None
        typed = cmd.verb in TEXT_VERBS and not self.chords()
        line = self.typed_line + (cmd.args["text"] if typed else "")
        v = self.text_rules(line)
        if v is not None:
            return Verdict(v.action, v.reason + TYPED_LINE_NOTE)
        if self.typed_overflow:
            return Verdict("confirm", f"the typed line is over {TYPED_LINE_CAP} characters, too long to check")
        return None

    def track_line(self, cmd: Command) -> None:
        """Update `typed_line` after a line that runs (command order)."""
        if cmd.verb in TEXT_VERBS and not self.chords():
            line = self.typed_line + cmd.args["text"]
            rest = line_after(line)
            if rest is not None:
                line, self.typed_overflow = rest, False
        elif self.enters_line(cmd):
            if not self.typed_line.endswith("\\"):
                self.typed_line, self.typed_overflow = "", False
                return
            line = self.typed_line + "\n"
        elif cmd.verb == "press" and cmd.args["keys"] == ["delete"]:
            line = self.typed_line[:-1]
        else:
            return
        if len(line) > TYPED_LINE_CAP:
            line, self.typed_overflow = line[-TYPED_LINE_CAP:], True
        self.typed_line = line

    def closes(self, cmd: Command) -> str | None:
        """The close reason when the line, with the keys held now, quits an app or closes a window or tab, else None."""
        keys = self.keys_down(cmd)
        if keys and (cmd.verb == "press" or not cmd.args.get("modifier") or keys - MODIFIER_KEYS):
            if any(c <= keys for c in self.close_combos):
                return f"{CLOSE_REASON}: {'+'.join(sorted(keys))}"
        if cmd.verb in TEXT_VERBS:
            held = self.held_keys()
            if held & CHORD_MODIFIERS:
                for ch in cmd.args["text"]:
                    chord = held | {typed_key(ch)}
                    if any(c <= chord for c in self.close_combos):
                        return f"{CLOSE_REASON}: {'+'.join(sorted(chord))}"
        return None

    async def finalize(self, cmd: Command, v: Verdict) -> Verdict:
        """Ask the user for confirmation in command order."""
        v = self.ordered_verdict(cmd, v)
        if v.action == "confirm" and self.live:
            ok = False
            if self.confirm is not None:
                try:
                    ok = await self.confirm(cmd, v)
                except Exception:
                    ok = False
            if ok:
                v.action, v.reason = "allow", v.reason + " (confirmed by user)"
                v.confirmed = True
            else:
                v.action, v.reason = "deny", v.reason + " (not confirmed)"
        if v.action != "deny":
            if cmd.verb == "hold":
                self.held.add(cmd.args["key"])
            elif cmd.verb == "release":
                if cmd.args["key"] == "all":
                    self.held.clear()
                else:
                    self.held.discard(cmd.args["key"])
            self.track_line(cmd)
        return v
