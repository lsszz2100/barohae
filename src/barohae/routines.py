"""Work the user asked to have registered as a routine. Kept on disk; it runs only when the user asks for it."""

from __future__ import annotations

import difflib
import json
import os
import re
from dataclasses import dataclass

from . import routines_en
from .lang import t
from .paths import data_dir

LIMIT = 100
_WORD = r"(?:루틴|루팅|반복\s*(?:작업|업무))"
_SAVE = re.compile(
    rf"^(?P<before>.*?)\s*{_WORD}\s*(?:으로|로|에|을|를)?\s*(?:새로\s*)?(?:등록|저장|추가)"
    r"(?P<verb>\s*(?:하고|한\s*(?:다음|뒤)에?|해\s*(?:놓|두)고|해서)?)(?P<after>.*)$",
    re.S,
)
_ASKED = re.compile(r"^\s*(?:좀\s*)?(?:해|하자|부탁|시켜|할게|할래|합시다|하고\s*싶)?[가-힣\s]*[.!~]*$")
_LIST = re.compile(
    rf"^(?:지금\s*|내\s*|등록(?:된|한)\s*|저장(?:된|한)\s*)*{_WORD}(?:들)?(?:은|이|을|를)?\s*"
    r"(?:목록|리스트|뭐|무엇|어떤|몇|전부|다)?(?:을|를|이|가)?\s*(?:보여|알려|말해|뭐|있|목록)[가-힣\s]*\??$"
)
_DROP = re.compile(rf"^(?P<name>.*?)\s*{_WORD}(?:을|를|은|는)?\s*(?:등록\s*)?(?:삭제|지워|제거|취소|빼|해제)[가-힣\s]*$")
_RUN = re.compile(
    rf"^(?P<name>.*?)\s*{_WORD}(?:을|를|대로|으로)?\s*(?P<how>.*?)\s*"
    r"(?:실행|시작|진행|돌려|해|하자|부탁|수행|가동)[가-힣\s]*[.!~]*$"
)
_RECENT = re.compile(
    r"^(?:(?:이|그|방금|아까|지금|위|직전|조금\s*전)(?:에)?\s*)+(?:(?:한|했던|시킨|말한|하던|하는)\s*)?"
    r"(?:거|것|걸|작업|일|내용)?(?:을|를|들)?$|^(?:이거|그거|이걸|그걸)$"
)
_SPLIT = re.compile(r"^(?P<task>.+?(?:는|하는|던|한|할)\s*(?:거|것|걸|작업|일)(?:을|를|은)?|.+[,:]|.+(?:줘|해|봐)[.,]?)\s+(?P<name>\S.{0,28})$", re.S)
_TAIL = re.compile(r"(?<=[거것걸업일])(?:을|를|은)$|[,:.]+$")
_LEAD = re.compile(r"^(?:이제|앞으로|그럼|그러면|자|야|음+|어+)[\s,]+")


@dataclass
class Answer:
    """What to tell the user, and what to run (task text, shown name)."""

    text: str = ""
    task: str = ""


def _norm(text: str) -> str:
    return re.sub(r"[\s.,!?~'\"]", "", text).lower()


class Routines:
    def __init__(self) -> None:
        self.path = data_dir() / "routines.json"
        self.all: dict[str, str] = {}
        try:
            saved = json.loads(self.path.read_text(encoding="utf-8"))
            self.all = {str(name): str(task) for name, task in saved.items()}
        except (OSError, ValueError, AttributeError):
            pass

    def _save(self) -> None:
        temp = self.path.with_suffix(".tmp")
        temp.write_text(json.dumps(self.all, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(temp, self.path)

    def find(self, name: str) -> str:
        wanted = _norm(name)
        if not wanted:
            return next(iter(self.all)) if len(self.all) == 1 else ""
        names = {_norm(n): n for n in self.all}
        if wanted in names:
            return names[wanted]
        partly = [n for key, n in names.items() if wanted in key or key in wanted]
        if len(partly) == 1:
            return partly[0]
        close = difflib.get_close_matches(wanted, names, 1, 0.65)
        return names[close[0]] if close and not partly else ""

    def names(self) -> str:
        return ", ".join(self.all)

    def about(self, text: str) -> bool:
        """Would `handle` answer this? Changes nothing."""
        text = _LEAD.sub("", " ".join(text.split()))
        if routines_en.read(text):
            return True
        return bool(re.search(_WORD, text)) and any(p.match(text) for p in (_SAVE, _LIST, _DROP, _RUN))

    def handle(self, text: str, recent: str = "") -> Answer | None:
        """None: not about routines, so it is an ordinary request. `recent` is what was asked last."""
        text = _LEAD.sub("", " ".join(text.split()))
        if english := routines_en.read(text):
            return self._english(text, recent, *english)
        if (m := _SAVE.match(text)) and (m["verb"].strip() or ":" in m["after"] or _ASKED.match(m["after"])):
            return self._register(m, recent)
        if _LIST.match(text):
            return self._list()
        if m := _DROP.match(text):
            return self._drop(m["name"])
        if m := _RUN.match(text):
            name = self.find(m["name"])
            if name:
                return self._run(name, text)
            if self.all and (not m["name"] or "루틴" in text):
                return Answer(self._unknown())
        return None

    def _english(self, text: str, recent: str, kind: str, name: str, task: str) -> Answer:
        if kind == "list":
            return self._list()
        if kind == "drop":
            return self._drop(name)
        if kind == "save":
            return self._keep(name, task or recent)
        found = self.find(name)
        return self._run(found, text) if found else Answer(self._unknown())

    def _list(self) -> Answer:
        if not self.all:
            return Answer(self._unknown())
        return Answer(t(f"등록된 루틴은 {self.names()}입니다.", f"Your routines: {self.names()}."))

    def _drop(self, name: str) -> Answer:
        name = self.find(name)
        if not name:
            return Answer(self._unknown())
        del self.all[name]
        self._save()
        return Answer(t(f"'{name}' 루틴을 지웠습니다.", f"Deleted the routine '{name}'."))

    def _run(self, name: str, text: str) -> Answer:
        return Answer(task=f"{self.all[name]} (routine '{name}'; the user just said: {text})")

    def _unknown(self) -> str:
        if not self.all:
            return t("등록된 루틴이 없습니다.", "No routine is saved yet.")
        return t(f"어떤 루틴인지 말씀해 주세요. {self.names()} 중에 있습니다.", f"Which routine? There is {self.names()}.")

    def _register(self, m: re.Match, recent: str) -> Answer:
        before, after = m["before"].strip(), m["after"].strip()
        name = task = ""
        if ":" in after:
            name, task = before, after.partition(":")[2].strip()
        elif _RECENT.match(before) or not before:
            task = recent
        elif s := _SPLIT.match(before):
            task, name = s["task"], s["name"]
            if _RECENT.match(task.strip(" ,:.")):
                task = recent
        else:
            words = before.split()
            for i in range(len(words) - 1, 0, -1):  # "방금 한 거 아침"
                if _RECENT.match(" ".join(words[:i])):
                    task, name = recent, " ".join(words[i:])
                    break
            else:
                task = before if len(words) > 1 else ""
                name = "" if task else before
                if not task:
                    task = recent
        task = _TAIL.sub("", task.strip())
        name = re.sub(r"(?:이라는|라는|이라고|라고|이란|란)$", "", _TAIL.sub("", name.strip())).strip()
        answer = self._keep(name, task)
        if task and m["verb"].strip() and re.search(r"실행|시작|진행|돌려|해", after):
            answer.task = task
        return answer

    def _keep(self, name: str, task: str) -> Answer:
        if not task:
            return Answer(
                t(
                    "어떤 작업을 등록할까요? 예: 메일 열고 새 메일 확인하는 거 아침 루틴으로 등록해줘.",
                    "What should the routine do? For example: save opening my mail as my morning routine.",
                )
            )
        name = name or task[:16].strip()
        if name not in self.all and len(self.all) >= LIMIT:
            return Answer(t("루틴이 너무 많습니다. 안 쓰는 루틴을 먼저 지워 주세요.", "There are too many routines. Delete one first."))
        self.all[name] = task
        self._save()
        return Answer(t(f"'{name}' 루틴으로 등록했습니다. 말씀하시면 실행합니다.", f"Saved as the routine '{name}'. Ask for it whenever you like."))
