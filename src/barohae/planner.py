"""Decides what to do next: looks again before giving up, takes in what the user adds, and keeps to a given time."""

from __future__ import annotations

import asyncio
import re
import time

from .desktop import WINDOWS, Desktop
from .durations import lasting, repeating
from .elements import ITEMS, ScreenReader, lines
from .engine.act.executor import INPUT_VERBS
from .engine.brain import Brain
from .engine.brain.loop import SEND_TARGET
from .executor import tell
from .lang import t

AFTER_ANSWER_S = 1.0
GLANCE_S = 1.5  # how old a look taken while the user was speaking may be
LOOK_AGAIN_S = (1.5, 3.0)  # before believing that something failed: a second and a third look
MAX_LOOKS = 6
TOUCH_S = 0.3  # after the first small reaction, before a finished task is believed
OTHER_WAYS = 2  # times the model is sent back to try another way before "it cannot be done" is accepted
REPEAT_WAIT_MS = 10000
CANNOT = re.compile(r"할 수 없|\b(?:can(?:no|'|’)?t|cannot) (?:do|be done)", re.I)
NOTED = "The user just said:"
DROPS = re.compile(r"그만|말고|취소|\b(?:stop|instead|cancel|never ?mind)\b", re.I)
CHANGES = re.compile(r"말고|취소|그만|아니|대신|잠깐|하지\s*마|바꿔|틀렸|멈춰|\b(?:instead|cancel|never ?mind|wait|stop|don['’]?t|actually|wrong|not that)\b", re.I)
NEEDS_USER = re.compile(
    r"로그인|비밀번호|인증|권한|결제|캡차|한도|\b(?:log|sign)(?:ged)?[ -]?in\b|password|verif|permission|payment|captcha|limit", re.I
)
GIVING_UP = re.compile(
    r"수(?:가|는)?\s*없|못\s*(?:했|찾|열|하|봤)|(?:보이|열리|나타나|뜨|확인되|파악되)지\s*(?:는\s*)?않|안\s*(?:보|열|떴|나타)|"
    r"실패|(?:여는|열리는|로딩)\s*중|"
    r"\b(?:can(?:no|'|’)?t|cannot|could(?: not|n['’]?t)|unable|not able|failed|not found|still (?:loading|opening)|"
    r"did(?: not|n['’]?t) (?:open|appear|load|work|show)|(?:is|are)(?: not|n['’]?t) (?:visible|open|there|available|on screen|showing))\b",
    re.I,
)


class WidgetBrain(Brain):
    desktop: Desktop
    reader: ScreenReader | None = None
    heard: list[str] = []
    has_session = False
    told = False
    began = 0.0
    lasts = 0  # seconds the user wants this to go on
    repeats = False
    acted = False  # something may still be opening because of this task or the command just before it
    looks = 0  # extra looks since the last action
    all_looks = 0
    doubt = False
    did: list[str] = []
    ways = 0
    acted_since_way = True
    last_move = 0.0

    def interrupt(self, reason="user input", keycode=None, at=None):
        """Using the widget, or nudging the mouse while the model still thinks, is not a takeover."""
        if reason in ("user key_down", "user scroll") and self._turn_commands == 0:
            return  # typing elsewhere while the model still thinks does not make its answer wrong
        if reason.startswith("user mouse"):
            now = time.monotonic()
            if self._answering or now - (self._answered_t or 0) < AFTER_ANSWER_S:
                return
            if reason == "user mouse_move":
                if self._turn_commands == 0 or now - self.last_move < 0.1:
                    return
                self.last_move = now
            if WINDOWS and self.desktop.pointer_on_widget():
                return
            window = getattr(self.executor, "window", None)
            if self._turn_commands == 0 and window and self.desktop.under_pointer() != window:
                return  # a click in another window leaves the answer usable
        super().interrupt(reason, keycode, at)

    async def _turn(self, turn):
        first = not self.told
        self.told = True
        self.hints = []
        if self.heard and (first or not self.has_session):
            self.hints.append("Speech recognition also heard: " + " / ".join(repr(t) for t in self.heard))
        frame = self.ring.newest()
        if self.reader and frame and frame.display:
            found = lines(await self.reader.read(self.desktop.target, GLANCE_S if first else 0), frame.display, frame, self.space == "norm1000")
            self.executor.named = {}
            for line in found:
                name, x, y = line.rsplit(" ", 2)
                self.executor.named[int(x), int(y)] = name.partition(" ")[2].strip('"')
            if found:
                self.hints.append(ITEMS + "; ".join(found))
        self.private_hints = list(self.hints)
        if self.lasts:
            left = self.lasts - self.elapsed()
            self.hints.append(
                f"Timed task: {left:.0f} s of {self.lasts} s still to go. Keep doing it; do not write done yet."
                if left > 0
                else f"Timed task: the {self.lasts} s are over. Finish with done."
            )
        if self._hold is None or self._hold.is_set():
            self.executor.show(t("생각 중…", "Thinking…"))
        self.doubt = False
        changes = self.ring.changes
        try:
            return await super()._turn(turn)
        finally:
            self._too_early()
            if self._done_summary is not None and any(NOTED in f for f in self.feedback):
                self._done_summary = None  # the user added something meanwhile
            if self.doubt:
                await self._look_again(changes)

    async def _dispatch(self, cmd, timing, frame, assessment=None, plan=None):
        """Do not let the model say that something failed before it has looked a second and a third time."""
        if cmd.verb in ("say", "done") and (self.doubt or self._gives_up(cmd.args["text"])):
            self.doubt = True
            self._turn_verbs.add("wait")  # the task goes on
            if assessment is not None:
                assessment.cancel()
            return
        if cmd.verb == "done" and any(NOTED in f for f in self.feedback):
            self._turn_verbs.add("wait")  # the user already asked for the next step: go straight on
            if assessment is not None:
                assessment.cancel()
            return
        if cmd.verb == "open" or (cmd.verb in INPUT_VERBS and cmd.verb not in ("wait", "move")):
            self.acted, self.looks, self.acted_since_way = True, 0, True
            self.did.append("type text" if cmd.verb == "type" else cmd.raw)
        await super()._dispatch(cmd, timing, frame, assessment, plan)

    def _sends(self, cmd, focused):
        """A click on something whose name is known sends only if the name says so."""
        name = self.executor.named.get((cmd.args.get("x"), cmd.args.get("y"))) if cmd.verb in ("click", "double") else None
        return bool(SEND_TARGET.search(name)) if name else super()._sends(cmd, focused)

    def _resend_verdict(self, cmd, v, sends):
        """Without approval questions, only the very same message to the same place is held back."""
        if not self.gate.confirmations and sends not in [key for _, key in self._sent]:
            return v
        return super()._resend_verdict(cmd, v, sends)

    async def _settle(self) -> bool:
        """One changed button is a reaction too. Without this the model is told that its click did nothing."""
        since, said = self._last_dispatch_t, len(self.feedback)
        waiting, first = asyncio.ensure_future(super()._settle()), None
        try:
            while self._done_summary is not None and not waiting.done():
                if self._touched(since):
                    first = first or time.monotonic()
                    if time.monotonic() - first > TOUCH_S:
                        self._last_mutating_cmd = None
                        return False
                await asyncio.wait([waiting], timeout=0.04)
            no_change = await waiting
        finally:
            waiting.cancel()
        if no_change and self._touched(since):
            del self.feedback[said:]
            return False
        return no_change

    def _touched(self, since: float | None) -> bool:
        seen = self.ring.last_touched_t
        return since is not None and seen is not None and seen > since

    def _stop_on_refused(self, cmd, why):
        """An app that is not known by that name can still be found another way."""
        if cmd.verb == "open":
            self.interrupt("needs_replan")  # what follows was meant for the window that did not open
        else:
            super()._stop_on_refused(cmd, why)

    def _gives_up(self, text: str) -> bool:
        if not self.acted or self.cfg.dry_run or not GIVING_UP.search(text) or NEEDS_USER.search(text):
            return False
        return self._more_looks() or (self.ways < OTHER_WAYS and self.acted_since_way)

    def _more_looks(self) -> bool:
        return self.looks < len(LOOK_AGAIN_S) and self.all_looks < MAX_LOOKS

    async def _look_again(self, changes: int) -> None:
        """Wait for the screen to change; it often already did while the model was writing."""
        if not self._more_looks():
            self.ways += 1
            self.acted_since_way = False
            self.executor.show(t("다른 방법을 찾는 중…", "Looking for another way…"))
            self.feedback.append(
                "It still does not work, and nothing was said yet. Work out from the screen why, then do it another way: "
                "the keyboard, a menu, a search, a direct address, another window. Do not repeat what already failed. "
                "Say that it cannot be done only if no other way is left."
            )
            return
        self.executor.show(t("다시 확인하는 중…", "Checking again…"))
        deadline = time.monotonic() + LOOK_AGAIN_S[min(self.looks, len(LOOK_AGAIN_S) - 1)]
        self.looks += 1
        self.all_looks += 1
        while self.ring.changes == changes and time.monotonic() < deadline:
            await asyncio.sleep(0.05)
        await asyncio.sleep(0.3)
        self.feedback.append(
            "You were about to say that it did not work. It may only have been slow, so nothing was said. This is look "
            f"{self.looks + 1} of {len(LOOK_AGAIN_S) + 1}: if it is on screen now, go on with the task. Do not open it again."
        )

    def elapsed(self) -> float:
        return time.monotonic() - self.began

    def _too_early(self) -> None:
        """Take back a done that comes before the time the user asked for, unless the work turned out impossible."""
        summary = self._done_summary
        if summary is None or self.elapsed() >= self.lasts or CANNOT.search(summary) or self.cfg.dry_run:
            return
        self._done_summary = None
        self.feedback.append(f"You wrote done after {self.elapsed():.0f} s, but the user wants {self.lasts} s. Go on.")

    def _asked(self):
        return super()._asked() and (not self.lasts or self.elapsed() >= self.lasts)

    def _repeats(self, cmd):
        return super()._repeats(cmd) and not self.repeats

    def _repeats_typing(self):
        return super()._repeats_typing() and not self.repeats

    def _after_repeat(self, changes0, result):
        if not self.repeats:
            return super()._after_repeat(changes0, result)
        self._retyped = False
        return False

    def plan_time(self, text: str) -> None:
        self.lasts, self.repeats = lasting(text), repeating(text)
        if self.repeats:
            self.executor.max_wait = REPEAT_WAIT_MS
            self.cfg.early_done_threshold = None

    def take_note(self, text: str) -> None:
        """The user said something while the task runs: plan again with it, keep the task going."""
        line = " ".join(text.split())
        tell(f"[note] {line}")
        self.task = f"{self.task} | The user then said: {line}"
        if more := lasting(line):
            self.plan_time(line)
            self.lasts = round(self.elapsed()) + more
            self.cfg.max_seconds = max(self.cfg.max_seconds, self.lasts + 300)
        elif DROPS.search(line):
            self.lasts, self.repeats = 0, False
        self.feedback.append(
            f"{NOTED} {line!r}. Often it is the next step: do it after what you are doing now. If it changes the "
            "task, do that instead. If it is a question, answer it "
            "with one short say line and go on with the task in the same reply; answering is not finishing, so write "
            "done only when the earlier request is finished too, unless the user dropped it."
        )
        if CHANGES.search(line):
            self.interrupt("needs_replan")  # what the model is writing now is no longer wanted
