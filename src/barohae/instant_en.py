"""English requests that need no AI. Like the Korean ones, only a whole sentence that is fully understood counts."""

from __future__ import annotations

import re
from urllib.parse import quote_plus

from . import apps
from .quick import NEW_TAB, Instant

BROWSERS = {"chrome": "chrome.exe", "google chrome": "chrome.exe", "edge": "msedge.exe", "microsoft edge": "msedge.exe", "whale": "whale.exe"}
SITES = {
    "google": "https://www.google.com/",
    "youtube": "https://www.youtube.com/",
    "gmail": "https://mail.google.com/",
    "google maps": "https://www.google.com/maps",
    "google drive": "https://drive.google.com/",
    "google calendar": "https://calendar.google.com/",
    "facebook": "https://www.facebook.com/",
    "instagram": "https://www.instagram.com/",
    "threads": "https://www.threads.net/",
    "twitter": "https://x.com/",
    "reddit": "https://www.reddit.com/",
    "linkedin": "https://www.linkedin.com/",
    "github": "https://github.com/",
    "wikipedia": "https://www.wikipedia.org/",
    "amazon": "https://www.amazon.com/",
    "netflix": "https://www.netflix.com/",
    "chatgpt": "https://chatgpt.com/",
    "chat gpt": "https://chatgpt.com/",
    "claude": "https://claude.ai/",
    "gemini": "https://gemini.google.com/",
    "naver": "https://www.naver.com/",
}
SEARCH = {
    "google": "https://www.google.com/search?q=",
    "youtube": "https://www.youtube.com/results?search_query=",
    "wikipedia": "https://en.wikipedia.org/w/index.php?search=",
    "naver": "https://search.naver.com/search.naver?query=",
}


def _any(names) -> str:
    return "|".join(re.escape(n) for n in sorted(names, key=len, reverse=True))


_BEFORE = re.compile(
    r"^(?:(?:please|now|then|and|also|okay|ok|hey|so|well|um+|uh+|barohae|can you|could you|would you|will you|"
    r"i want you to|i'd like you to|let's|just|quickly)[\s,]+)+",
    re.I,
)
_AFTER = re.compile(r"[\s,]+(?:please|now|for me|right now|thanks|thank you)$", re.I)
_OPEN = r"(?:open(?: up)?|launch|start|bring up|pull up)"
_GO = rf"(?:{_OPEN}|go to|visit|take me to|show me|navigate to)"
_IN = rf"(?:\s+(?:in|on|with|using)\s+(?P<browser>{_any(BROWSERS)}))?"
_NEW = r"(?:(?:a|an|one|another)\s+)?(?:(?:new|blank|empty|fresh)\s+)+tab"
_NEW_TAB = re.compile(rf"^(?:{_OPEN}|make|create|add|give me)\s+{_NEW}{_IN}$", re.I)
_BROWSER_AND_TAB = re.compile(rf"^{_OPEN}\s+(?P<browser>{_any(BROWSERS)})\s+(?:and|with)\s+(?:then\s+)?(?:{_OPEN}\s+)?{_NEW}(?:\s+in it)?$", re.I)
_SITE = re.compile(rf"^{_GO}\s+(?P<site>{_any(SITES)})(?:\.com)?(?:\s+(?:in|on) a new tab)?{_IN}$", re.I)
_SEARCH = re.compile(rf"^(?:search|look)\s+(?:on\s+)?(?P<site>{_any(SEARCH)})\s+for\s+(?P<query>.+)$", re.I)
_SEARCH_ON = re.compile(rf"^(?:search|look)\s+(?:for\s+)?(?P<query>.+?)\s+(?:on|in|with)\s+(?P<site>{_any(SEARCH)})$", re.I)
_GOOGLE = re.compile(r"^google\s+(?P<query>(?!maps?$|drive$|chrome$|calendar$).+)$", re.I)
_APP = re.compile(rf"^{_OPEN}\s+(?:(?:the|my)\s+)?(?P<app>\S.{{0,38}}?)$", re.I)
_SEVERAL_STEPS = re.compile(r"\b(?:and|then)\s+(?:\w+\s+){0,2}?(?:open|click|play|send|tell|go|show|read|copy|write|save|download|find)\b", re.I)

_SOME = r"(?:\s+(?:a (?:little )?bit|a little|more|some more|further|again))*"
_TAB = r"(?:(?:this|the|current|the current)\s+)?tab"
_PAGE = r"(?:(?:this|the)\s+)?(?:page|site|website)"
_WINDOW = r"(?:(?:this|the|the current)\s+)?window"
_SOUND = r"(?:(?:the|my)\s+)?(?:volume|sound)"
# (pattern, keys, reply, only in a browser)
_KEYS = [
    (rf"close {_TAB}", "ctrl+w", "Closed the tab.", True),
    (r"(?:reopen|restore|open)(?: (?:the|my))? (?:last )?(?:closed|last) tab(?: again)?", "ctrl+shift+t", "Opened the closed tab again.", True),
    (r"(?:go to (?:the )?|switch to (?:the )?)?next tab", "ctrl+tab", "Next tab.", True),
    (r"(?:go to (?:the )?|switch to (?:the )?)?previous tab", "ctrl+shift+tab", "Previous tab.", True),
    (r"(?:go )?back(?: (?:to )?(?:a|one|the (?:last|previous)) page)?|previous page", "alt+left", "Went back.", True),
    (r"(?:go )?forward(?: (?:a|one) page)?", "alt+right", "Went forward.", True),
    (rf"(?:refresh|reload)(?: {_PAGE}| it)?", "f5", "Refreshed.", True),
    (rf"(?:scroll|page|go) down{_SOME}", "pagedown", "Scrolled down.", True),
    (rf"(?:scroll|page|go) up{_SOME}", "pageup", "Scrolled up.", True),
    (r"(?:go|scroll)(?: back| up| all the way(?: up)?)? to the (?:very )?top(?: of the page)?", "ctrl+home", "At the top.", True),
    (r"(?:go|scroll)(?: down| all the way(?: down)?)? to the (?:very )?(?:bottom|end)(?: of the page)?", "ctrl+end", "At the bottom.", True),
    (rf"zoom in{_SOME}|make (?:the )?(?:text|page) (?:bigger|larger)", "ctrl+plus", "Zoomed in.", True),
    (rf"zoom out{_SOME}|make (?:the )?(?:text|page) smaller", "ctrl+minus", "Zoomed out.", True),
    (rf"(?:turn|crank) (?:up {_SOUND}|{_SOUND} up){_SOME}|(?:raise|increase) {_SOUND}|volume up|(?:make it )?louder", "volumeup*4", "Turned the volume up.", False),
    (rf"turn (?:down {_SOUND}|{_SOUND} down){_SOME}|(?:lower|reduce|decrease) {_SOUND}|volume down|(?:make it )?quieter", "volumedown*4", "Turned the volume down.", False),
    (rf"(?:un)?mute(?: {_SOUND}| the computer| my pc)?|turn (?:off {_SOUND}|{_SOUND} off)", "volumemute", "Pressed mute.", False),
    (r"(?:show|go to)(?: me)? (?:the|my) desktop|minimi[sz]e (?:all|everything|all (?:the )?windows)", "win+d", "Here is the desktop.", False),
    (rf"maximi[sz]e(?: {_WINDOW}| it)?", "win+up", "Maximised the window.", False),
    (rf"minimi[sz]e(?: {_WINDOW}| it)?", "minimize", "Minimised the window.", False),
]  # fmt: skip
_KEYS = [(re.compile(f"^(?:{pattern})$", re.I), keys, reply, browser) for pattern, keys, reply, browser in _KEYS]


def _proper(name: str) -> str:
    known = {"youtube": "YouTube", "github": "GitHub", "linkedin": "LinkedIn", "chatgpt": "ChatGPT", "chat gpt": "ChatGPT"}
    return known.get(name.lower(), name.title() if name.islower() else name)


def match(text: str, front_exe: str | None = None) -> Instant | None:
    s = re.sub(r"\s+", " ", text.replace("\u2019", "'")).strip().rstrip(".!?~, ")
    s = _BEFORE.sub("", s)
    while (shorter := _AFTER.sub("", s)) != s:
        s = shorter
    in_browser = front_exe in BROWSERS.values()
    for pattern, keys, reply, browser_only in _KEYS:
        if pattern.match(s):
            return Instant(reply, keys=keys) if in_browser or not browser_only else None
    if m := _BROWSER_AND_TAB.match(s):
        return Instant("Opened a new tab.", NEW_TAB, BROWSERS[m["browser"].lower()])
    if m := _NEW_TAB.match(s):
        browser = BROWSERS.get((m["browser"] or "").lower())
        if browser is None and not in_browser:
            return None  # which app's tab? the model looks at the screen
        return Instant("Opened a new tab.", NEW_TAB, browser or front_exe)
    if m := _SITE.match(s):
        site = m["site"].lower()
        return Instant(f"Opened {_proper(site)}.", SITES[site], BROWSERS.get((m["browser"] or "").lower()))
    if (m := _SEARCH.match(s) or _SEARCH_ON.match(s) or _GOOGLE.match(s)) and not _SEVERAL_STEPS.search(m["query"]):
        site = m.groupdict().get("site", "google").lower()
        return Instant(f"Searched {_proper(site)} for {m['query']}.", SEARCH[site] + quote_plus(m["query"]))
    if (m := _APP.match(s)) and (found := apps.find(m["app"])):
        return Instant(f"Opened {_proper(m['app'])}.", app=found)
    return None
