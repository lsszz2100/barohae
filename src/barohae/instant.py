"""Korean requests that need no AI: sites, searches, apps, and everyday browser and window keys.

`match` only accepts a whole sentence it fully understands; anything else returns None and goes to the model.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import quote

from . import apps

NEW_TAB = "https://www.google.com/"
BROWSERS = {"크롬": "chrome.exe", "엣지": "msedge.exe", "에지": "msedge.exe", "웨일": "whale.exe"}
SITES = {
    "네이버": "https://www.naver.com/",
    "유튜브": "https://www.youtube.com/",
    "구글": "https://www.google.com/",
    "다음": "https://www.daum.net/",
    "지메일": "https://mail.google.com/",
    "페이스북": "https://www.facebook.com/",
    "인스타그램": "https://www.instagram.com/",
    "인스타": "https://www.instagram.com/",
    "스레드": "https://www.threads.net/",
    "깃허브": "https://github.com/",
    "챗지피티": "https://chatgpt.com/",
    "클로드": "https://claude.ai/",
    "제미나이": "https://gemini.google.com/",
    "쿠팡": "https://www.coupang.com/",
    "네이버 지도": "https://map.naver.com/",
    "네이버 메일": "https://mail.naver.com/",
}
SEARCH = {
    "네이버": "https://search.naver.com/search.naver?query=",
    "유튜브": "https://www.youtube.com/results?search_query=",
    "구글": "https://www.google.com/search?q=",
}
APPS = {"메모장": "notepad.exe", "계산기": "calc.exe", "탐색기": "explorer.exe", "그림판": "mspaint.exe"}

_ASK = r"(?:\s*(?:줘|줘요|봐|봐요|주세요|줄래|라|라고|라니까|달라고))?"
_BROWSER = r"(?:(?P<browser>크롬|엣지|에지|웨일)(?:\s*(?:브라우저|창))?(?:에서|에다가?|으로|로|에)?\s*)?"
_OPEN = (
    rf"(?:(?:열어|켜|틀어|띄워|추가해|만들어|들어가|접속해|이동해|실행해|가){_ASK}"
    r"|(?:열|켜|접속하|들어가|이동하|실행하)(?:라고|라니까|자))"
)
_COUNT = r"(?:하나|한\s*개|1\s*개)?(?:를|만)?\s*"
_TAB = r"(?:(?:새로운|새|빈)\s*)?(?:탭|텝)(?:을|를)?\s*(?:하나|한\s*개)?(?:를|만)?\s*(?:더\s*)?"
_FILLER = re.compile(r"^(?:오케이|음+|자|야|어|응|아니|그럼|그러면|이제|지금|저기|거기서?|거기에|여기서?|빨리|바로|그냥)[\s,]+")
_names = "|".join(sorted(SITES, key=len, reverse=True))
_NEW_TAB = re.compile(rf"^{_BROWSER}{_TAB}{_OPEN}$")
_START_AND = r"(?:열고|켜고|띄우고|실행하고|열어서|켜서|띄워서|실행해서|들어가서)"
_BROWSER_AND_TAB = re.compile(
    rf"^(?:구글\s*)?(?P<browser>크롬|엣지|에지|웨일)(?:\s*(?:브라우저|창))?(?:을|를)?\s*{_COUNT}{_START_AND}\s*"
    rf"(?:그리고\s*)?(?:거기(?:에|서|에서|에다가?)?\s*)?{_TAB}{_OPEN}$"
)
_SITE = re.compile(
    rf"^{_BROWSER}(?:{_TAB}(?:에|에서|로)?\s*)?(?P<site>{_names})(?:\s*(?:사이트|홈페이지|창|탭|텝))?(?:을|를|에|으로|로)?\s*(?:하나\s*)?{_OPEN}$"
)
_SEARCH = re.compile(
    rf"^{_BROWSER}(?P<site>{'|'.join(SEARCH)})(?:에서|에)\s*(?P<query>.+?)(?:을|를)?\s*(?:검색|찾아)(?:해)?(?:\s*(?:줘|줘요|봐|봐요|주세요))?$"
)
_APP = re.compile(rf"^(?P<app>{'|'.join(APPS)})(?:을|를)?\s*(?:하나\s*)?{_OPEN}$")
_ANY_APP = re.compile(rf"^(?P<app>\S.{{0,28}}?)(?:을|를)?\s*(?:하나\s*)?{_OPEN}$")
_SEVERAL_STEPS = re.compile(r"하고|그리고|열고|다음에|한\s*뒤|들어가서|열어서|찾아서|해서")

_DO = rf"(?:\s*(?:해{_ASK}|하자|하라고))?"
_THIS = r"(?:(?:이|현재|지금)\s*)?"
# (pattern, keys, reply, only in a browser)
_KEYS = [
    (rf"{_THIS}(?:탭|텝)(?:을|를)?\s*(?:하나\s*)?닫아{_ASK}", "ctrl+w", "탭을 닫았습니다.", True),
    (rf"닫은\s*(?:탭|텝)(?:을|를)?\s*(?:다시\s*)?열어{_ASK}", "ctrl+shift+t", "닫은 탭을 다시 열었습니다.", True),
    (rf"다음\s*(?:탭|텝)(?:으로|로)?(?:\s*(?:가|넘어가|이동해){_ASK})?", "ctrl+tab", "다음 탭입니다.", True),
    (rf"이전\s*(?:탭|텝)(?:으로|로)?(?:\s*(?:가|넘어가|이동해){_ASK})?", "ctrl+shift+tab", "이전 탭입니다.", True),
    (rf"(?:뒤로|이전\s*(?:페이지|화면)(?:으로|로)?)(?:\s*가기)?(?:\s*(?:가|돌아가){_ASK})?", "alt+left", "뒤로 갔습니다.", True),
    (rf"앞으로(?:\s*가기)?(?:\s*가{_ASK})?", "alt+right", "앞으로 갔습니다.", True),
    (rf"새로\s*고침{_DO}", "f5", "새로고침했습니다.", True),
    (rf"(?:화면(?:을)?\s*)?(?:조금\s*)?(?:아래로\s*)?(?:스크롤\s*)?내려{_ASK}", "pagedown", "내렸습니다.", True),
    (rf"(?:화면(?:을)?\s*)?(?:조금\s*)?(?:위로\s*)?(?:스크롤\s*)?올려{_ASK}", "pageup", "올렸습니다.", True),
    (rf"맨\s*위로(?:\s*(?:가|올려){_ASK})?", "ctrl+home", "맨 위입니다.", True),
    (rf"맨\s*(?:아래|밑)로(?:\s*(?:가|내려){_ASK})?", "ctrl+end", "맨 아래입니다.", True),
    (rf"(?:화면|글씨|글자)(?:을|를)?\s*(?:크게|확대){_DO}", "ctrl+plus", "확대했습니다.", True),
    (rf"(?:화면|글씨|글자)(?:을|를)?\s*(?:작게|축소){_DO}", "ctrl+minus", "축소했습니다.", True),
    (rf"(?:소리|볼륨|음량)(?:을|를)?\s*(?:좀\s*)?(?:더\s*)?(?:키워|올려|높여|크게\s*해){_ASK}", "volumeup*4", "소리를 키웠습니다.", False),
    (rf"(?:소리|볼륨|음량)(?:을|를)?\s*(?:좀\s*)?(?:더\s*)?(?:줄여|내려|낮춰|작게\s*해){_ASK}", "volumedown*4", "소리를 줄였습니다.", False),
    (rf"(?:음소거{_DO}|소리(?:를)?\s*꺼{_ASK})", "volumemute", "음소거를 눌렀습니다.", False),
    (rf"(?:바탕\s*화면(?:을)?\s*보여{_ASK}|창(?:을)?\s*(?:모두|전부|다)\s*내려{_ASK})", "win+d", "바탕 화면입니다.", False),
    (rf"{_THIS}창(?:을)?\s*(?:최대화{_DO}|크게\s*해{_ASK})", "win+up", "창을 키웠습니다.", False),
    (rf"{_THIS}창(?:을)?\s*(?:최소화{_DO}|내려{_ASK})", "minimize", "창을 내렸습니다.", False),
]  # fmt: skip
_KEYS = [(re.compile(f"^{pattern}$"), keys, reply, browser) for pattern, keys, reply, browser in _KEYS]


@dataclass(frozen=True)
class Instant:
    reply: str
    url: str = ""
    browser: str | None = None  # exe name; None: the browser in front, else the default one
    app: str = ""
    keys: str = ""


def match(text: str, front_exe: str | None = None) -> Instant | None:
    s = re.sub(r"\s+", " ", text).strip().rstrip(".!?~ ")
    while m := _FILLER.match(s):
        s = s[m.end() :]
    in_browser = front_exe in BROWSERS.values()
    for pattern, keys, reply, browser_only in _KEYS:
        if pattern.match(s):
            return Instant(reply, keys=keys) if in_browser or not browser_only else None
    if m := _BROWSER_AND_TAB.match(s):
        return Instant("새 탭을 열었습니다.", NEW_TAB, BROWSERS[m["browser"]])
    if m := _NEW_TAB.match(s):
        browser = BROWSERS.get(m["browser"] or "")
        if browser is None and not in_browser:
            return None  # which app's tab? the model looks at the screen
        return Instant("새 탭을 열었습니다.", NEW_TAB, browser or front_exe)
    if m := _SITE.match(s):
        return Instant(f"{m['site']} 열었습니다.", SITES[m["site"]], BROWSERS.get(m["browser"] or ""))
    if (m := _SEARCH.match(s)) and not _SEVERAL_STEPS.search(m["query"]):
        url = SEARCH[m["site"]] + quote(m["query"])
        return Instant(f"{m['site']}에서 {m['query']} 검색했습니다.", url, BROWSERS.get(m["browser"] or ""))
    if m := _APP.match(s):
        return Instant(f"{m['app']} 열었습니다.", app=APPS[m["app"]])
    if (m := _ANY_APP.match(s)) and (found := apps.find(m["app"])):
        return Instant(f"{m['app']} 열었습니다.", app=found)
    return None


# "열고", "열어서", "연 다음에": a step that is settled although the sentence goes on.
_STEPS = [
    (r"(?:열고|열어서|연\s*(?:다음|뒤|후)에?|열어\s*놓고|열어\s*두고)", "열어"),
    (r"(?:켜고|켜서|켠\s*(?:다음|뒤|후)에?)", "켜"),
    (r"(?:띄우고|띄워서|띄운\s*(?:다음|뒤|후)에?)", "띄워"),
    (r"(?:틀고|틀어서)", "틀어"),
    (r"(?:닫고|닫아서|닫은\s*(?:다음|뒤|후)에?)", "닫아"),
    (r"(?:들어가고|들어가서|들어간\s*(?:다음|뒤|후)에?)", "들어가"),
    (r"(?:내리고|내려서)", "내려"),
    (r"(?:키우고)", "키워"),
    (r"(?:줄이고)", "줄여"),
    (r"(?:하고|해서|한\s*(?:다음|뒤|후)에?)", "해"),
]
_STEPS = [(re.compile(rf"\s*{ending}$"), " " + word) for ending, word in _STEPS]


def order(text: str) -> str:
    """The step as an order of its own: "구글 탭을 열고" -> "구글 탭을 열어"."""
    s = re.sub(r"\s*(?:그리고|그다음에?)$", "", text.strip())
    for ending, word in _STEPS:
        if ending.search(s):
            s = ending.sub(word, s).strip()
            return re.sub(r"(검색|접속|실행|이동|클릭|입력|저장|복사|선택|새로고침|재생) 해$", r"\1해", s)
    return s


def pick(texts: list[str], front_exe: str | None = None) -> tuple[str, Instant | None]:
    """The first of the speech recogniser's guesses that is a known request, else its best guess."""
    for text in texts:
        if todo := match(text, front_exe):
            return text, todo
    return texts[0], None
