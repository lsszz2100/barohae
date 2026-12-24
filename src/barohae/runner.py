"""The process that looks at the screen and acts. It stays loaded and takes one task after another.

stdin, one JSON object per line:
  {"run": {...}}              start a task (see Job)
  {"answer": true, "id": 1}   reply to a "[confirm] {...}" line
  {"note": "..."}             what the user says while the task runs; "[note] ..." confirms it was taken
  {"stop": true}              stop now
  {"go": true}                carry out a task that was started with "held"
  {"glance": 1, "window": 2}  look at this display and window now: a request is being spoken
stdout: the engine's log, "[step] ..." with what it is doing now, then "[end] <code>" when a task is over and the next one can start.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import sys
import tempfile
import threading
import time
from dataclasses import replace
from pathlib import Path

from . import apps
from .desktop import WINDOWS, Desktop
from .durations import lasting, repeating
from .elements import ITEMS, ScreenReader, lines
from .engine.act.backend import make_input_backend
from .engine.act.events import OSEvent
from .engine.act.executor import INPUT_VERBS, ExecResult, Executor
from .engine.act.interrupt import UserInputMonitor
from .engine.brain import Brain, BrainConfig, Printer
from .engine.capture.backends import make_backend
from .engine.capture.capturer import Capturer
from .engine.capture.displays import cursor_position, pick_display
from .engine.capture.gate import ChangeGate, encode_jpeg
from .engine.capture.ring import FrameRing
from .engine.clock import SessionClock
from .engine.commands import describe_command
from .engine.config import Config
from .engine.decide import get_decider
from .engine.open_links import link_error
from .engine.providers import get_provider
from .engine.safety import KillSwitch, SafetyGate
from .engine.safety.gate import CLOSE_REASON
from .engine.tasks import TaskStore
from .engine.telemetry import Telemetry
from .engine.types import Frame
from .paths import data_dir
from .pointer import Pointer, step_text
from .rules import RULES, SELF_ACTIONS

CONFIRM_S = 600
AFTER_ANSWER_S = 1.0
MAX_WAIT_MS = 1500
OPEN_S = 2.5  # longest wait for something just opened to come to the front
LOOK_AGAIN_S = (1.5, 3.0)  # before believing that something failed: a second and a third look
MAX_LOOKS = 6
OTHER_WAYS = 2  # times the model is sent back to try another way before "it cannot be done" is accepted
SELF = re.compile(r"barohae ([a-z-]+)")  # what the model may do to the widget itself
NEEDS_USER = re.compile(r"로그인|비밀번호|인증|권한|결제|캡차|한도")
RECOVERIES = 2  # times a task that broke off is taken up again
OPENS = ("open", "click", "double", "press")
MOUSE_EVENTS = ("mouse_move", "mouse_drag", "mouse_down", "mouse_up", "scroll")
MOUSE_BACK_S = 0.04  # some programs look where the mouse is just after the click
USER_DRAG_S = 3.0
MAY_OPEN_S = 5.0  # a window that comes up this soon after such an action belongs to the task
REPEAT_WAIT_MS = 10000
HELD_S = 15  # a held task that never gets its go is dropped
def api_error(error: str) -> str:
    """Why the vendor did not answer, in words the user can act on."""
    if re.search(r"HTTP 429|RESOURCE_EXHAUSTED", error):
        return "이 API 키의 사용 한도가 찼습니다. 잠시 후 다시 시도하거나 설정에서 다른 모델이나 AI를 선택해 주세요."
    if re.search(r"HTTP 40[13]|API key not valid", error):
        return "API 키가 거절됐습니다. 설정에서 키를 다시 확인해 주세요."
    if "HTTP 404" in error:
        return "이 키로는 선택한 모델을 쓸 수 없습니다. 설정에서 다른 모델을 골라 주세요."
    if re.search(r"HTTP 5\d\d", error):
        return "AI 서버가 바빠서 답하지 못했습니다. 잠시 후 다시 말씀해 주세요."
    return "AI가 답하지 못했습니다. 인터넷 연결을 확인하고 다시 말씀해 주세요."


AGAIN = -1
CANNOT = "할 수 없"
GIVING_UP = re.compile(
    r"수(?:가|는)?\s*없|못\s*(?:했|찾|열|하|봤)|(?:보이|열리|나타나|뜨|확인되|파악되)지\s*(?:는\s*)?않|안\s*(?:보|열|떴|나타)|"
    r"실패|(?:여는|열리는|로딩)\s*중"
)
FPS = 8.0
REACTION_S = 1.0
GLANCE_S = 1.5  # how old a look taken while the user was speaking may be
STOP_S = 0.25  # time to end by itself before a waiting model call is cut off


def tell(line: str) -> None:
    print(line, flush=True)


class WidgetExecutor(Executor):
    """Adds `open "https://..."` and keeps keys out of the widget."""

    desktop: Desktop
    max_wait = MAX_WAIT_MS
    arrow: Pointer | None = None  # `pointer` is the engine's name for the last position
    named: dict[tuple[int, int], str] = {}  # clickable items by position
    step = ""
    window = None  # where the task works
    last: tuple[str, float] = ("", 0.0)  # last action and when
    home: tuple[float, float] | None = None  # where the user's mouse belongs while it is borrowed
    left_at: tuple[float, float] | None = None

    def show(self, step: str) -> None:
        """Tell the user what happens now, next to the mouse and in the widget."""
        if not step or step == self.step:
            return
        self.step = step
        tell(f"[step] {step}")
        if self.arrow and self.live:
            self.arrow.step(step)

    async def _post_events(self, res):
        """The arrow is the AI's own mouse. Windows has only one real mouse, so it is borrowed for the moment of the
        click and put back where the user had it."""
        aimed = [e for e in res.events if e.kind in MOUSE_EVENTS and e.x is not None]
        if not (self.live and WINDOWS and aimed):
            return await super()._post_events(res)
        if self.arrow:
            await asyncio.sleep(self.arrow.glide((aimed[0].x, aimed[0].y)))
        await self.mouse_free()
        if self.killswitch.stopped:
            res.error = "stopped by kill switch"
            return None
        now = cursor_position()
        if self.home is None or now != self.left_at:  # not still where a hover left it
            self.home = now
        if self.arrow and any(e.kind == "mouse_down" for e in aimed):
            self.arrow.click()
            if aimed[-1].kind == "mouse_up" and any(e.kind == "mouse_drag" for e in aimed):
                self.arrow.glide((aimed[-1].x, aimed[-1].y))
        try:
            return await super()._post_events(res)
        finally:
            if res.command.verb == "move" or self.held.button:  # a menu that opens under the mouse needs it there
                self.left_at = cursor_position()
            else:
                await asyncio.sleep(MOUSE_BACK_S)
                self.give_back()

    def give_back(self) -> None:
        """Put the user's mouse back where it was."""
        home, self.home = self.home, None
        if home:
            self.backend.post(OSEvent("mouse_move", *home))

    async def mouse_free(self) -> None:
        """Wait while the user drags something."""
        until = time.monotonic() + USER_DRAG_S
        while self.desktop.mouse_down() and time.monotonic() < until and not self.killswitch.stopped:
            await asyncio.sleep(0.03)

    async def execute(self, cmd, frame):
        at = (cmd.args.get("x"), cmd.args.get("y"))
        self.show(step_text(cmd.verb, cmd.args, self.named.get(at, "")))
        if not self.live or not WINDOWS:
            return await super().execute(cmd, frame)
        if cmd.verb == "open":
            result = ExecResult(cmd)
            url = cmd.args["text"]
            if (own := SELF.fullmatch(url.replace("%20", " "))) and own[1] in SELF_ACTIONS:
                tell(f"[self] {own[1]}")
                result.injected, result.posted_t = True, self.clock.now()
                return result
            if url.startswith(("https://", "http://")):
                result.error = link_error(url)
                target = {"url": url}
            else:
                target = {"app": apps.find(url.replace("%20", " "))}
                if not target["app"]:
                    result.error = "no installed app has exactly that name; press win, type the name and press return"
            if not result.error:
                before = self.desktop.front()
                await asyncio.to_thread(self.desktop.launch, **target)
                await self.opened(before)
                result.injected = True
                self.last = ("open", time.monotonic())
            result.posted_t = self.clock.now()
            return result
        if cmd.verb == "wait":
            cmd.args["ms"] = min(cmd.args["ms"], self.max_wait)
        elif cmd.verb in INPUT_VERBS:
            await asyncio.to_thread(self.desktop.focus_target)
            await self.hold_focus()
        result = await super().execute(cmd, frame)
        if cmd.verb in INPUT_VERBS and cmd.verb != "wait":
            self.last = (cmd.verb, time.monotonic())
        return result

    async def hold_focus(self) -> None:
        """Keys must not go to a window that popped up by itself, such as a chat message."""
        verb, when = self.last
        if verb in OPENS and time.monotonic() - when < MAY_OPEN_S:
            self.window = self.desktop.front()[0]
        elif await asyncio.to_thread(self.desktop.keep_front, self.window):
            tell("back to the task's window")
        else:
            self.window = self.desktop.front()[0]

    async def opened(self, before: tuple) -> None:
        """Go on as soon as the new window or page is in front."""
        deadline = time.monotonic() + OPEN_S
        while time.monotonic() < deadline and self.desktop.front() == before:
            await asyncio.sleep(0.05)
        await asyncio.sleep(0.2)  # time to draw


NOTED = "The user just said:"
CHANGES = re.compile(r"말고|취소|그만|아니|대신|잠깐|하지\s*마|바꿔|틀렸|멈춰")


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
            self.executor.show("생각 중…")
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
            self.executor.show("다른 방법을 찾는 중…")
            self.feedback.append(
                "It still does not work, and nothing was said yet. Work out from the screen why, then do it another way: "
                "the keyboard, a menu, a search, a direct address, another window. Do not repeat what already failed. "
                "Say that it cannot be done only if no other way is left."
            )
            return
        self.executor.show("다시 확인하는 중…")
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
        if summary is None or self.elapsed() >= self.lasts or CANNOT in summary or self.cfg.dry_run:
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
        elif any(word in line for word in ("그만", "말고", "취소")):
            self.lasts, self.repeats = 0, False
        self.feedback.append(
            f"{NOTED} {line!r}. Often it is the next step: do it after what you are doing now. If it changes the "
            "task, do that instead. If it is a question, answer it "
            "with one short say line and go on with the task in the same reply; answering is not finishing, so write "
            "done only when the earlier request is finished too, unless the user dropped it."
        )
        if CHANGES.search(line):
            self.interrupt("needs_replan")  # what the model is writing now is no longer wanted


class Runner:
    def __init__(self) -> None:
        self.desktop = Desktop()
        self.reader = ScreenReader() if WINDOWS else None
        self.jobs: asyncio.Queue[dict | None] = asyncio.Queue()
        self.answers: asyncio.Queue[dict] = asyncio.Queue()
        self.brain: WidgetBrain | None = None
        self.stop: KillSwitch | None = None
        self.work: asyncio.Future | None = None
        self.pointer = Pointer() if WINDOWS else None
        self.questions = 0
        self.held: asyncio.Event | None = None
        self.look: tuple[float, int, Frame | None] = (0.0, 0, None)
        self.looking = threading.Lock()

    def listen(self, loop: asyncio.AbstractEventLoop) -> None:
        for line in sys.stdin:
            message = json.loads(line)
            if message.get("stop") and self.stop:
                self.stop.trigger("stopped from the widget")
            loop.call_soon_threadsafe(self.receive, message)
        loop.call_soon_threadsafe(self.jobs.put_nowait, None)

    def receive(self, message: dict) -> None:
        if "run" in message:
            self.jobs.put_nowait(message["run"])
        elif "glance" in message and not self.brain:
            if self.reader:
                self.reader.glance(message["window"])
            asyncio.get_running_loop().run_in_executor(None, self.glance, message["glance"])
        elif "go" in message and self.brain:
            self.brain.began = time.monotonic()
            if self.held:
                self.held.set()
                self.brain.executor.show("생각 중…")
        elif "stop" in message and self.work:
            asyncio.get_running_loop().call_later(STOP_S, self.work.cancel)
        elif "answer" in message:
            self.answers.put_nowait(message)
        elif "note" in message and self.brain:
            self.brain.take_note(message["note"])

    def glance(self, index: int) -> None:
        if not self.looking.acquire(blocking=False):
            return
        try:
            when, display = time.monotonic(), pick_display(index)
            image = make_backend().grab(display, Config().max_edge)
            jpeg = encode_jpeg(image, Config().jpeg_quality)
            frame = Frame(jpeg=jpeg, width=image.width, height=image.height, t=0.0, display=display)
            self.look = (when, index, frame)
        except (OSError, RuntimeError):
            pass
        finally:
            self.looking.release()

    async def confirm(self, cmd, verdict) -> bool:
        """Ask in the widget. No answer counts as no."""
        if CLOSE_REASON in verdict.reason:
            return True  # apps ask about unsaved changes themselves
        self.questions += 1
        number = self.questions
        while not self.answers.empty():
            self.answers.get_nowait()
        question = {"id": number, "what": describe_command(cmd), "why": verdict.reason}
        tell("[confirm] " + json.dumps(question, ensure_ascii=False))
        deadline = time.monotonic() + CONFIRM_S
        ok = False
        while time.monotonic() < deadline and not (self.stop and self.stop.stopped):
            try:
                answer = await asyncio.wait_for(self.answers.get(), 0.1)
            except asyncio.TimeoutError:
                continue
            if answer.get("id") == number:
                ok = answer["answer"] is True
                break
        tell(f"[confirm-done] {number}")
        return ok

    async def run(self, job: dict, folder: Path) -> int:
        live = job["live"]
        if job.get("key_env"):
            os.environ[job["key_env"]] = job["key"]
        config = Config(provider=job["provider"], max_seconds=job["seconds"], display=job["display"], fps=FPS)
        if job.get("bridge"):
            config.base_urls["openai-compatible"] = job["bridge"]
        clock = SessionClock()
        out = Printer(clock)
        log = Telemetry(data_dir() / "logs", clock, enabled=os.environ.get("BAROHAE_LOG") == "1")
        self.stop = stop = KillSwitch()
        executor = WidgetExecutor(make_input_backend(live), clock, stop, live=live)
        executor.desktop, executor.arrow = self.desktop, self.pointer
        loop = asyncio.get_running_loop()

        def capture_lost() -> None:
            stop.trigger("screen capture failed")
            loop.call_soon_threadsafe(executor.release_all)

        ring = FrameRing(config.ring_size)
        when, seen, look = self.look
        if look and seen == job["display"] and time.monotonic() - when < GLANCE_S:
            ring.push(replace(look, t=clock.now()))
        capturer = Capturer(
            make_backend(), pick_display(config.display), clock, ring, fps=config.fps, max_edge=config.max_edge,
            jpeg_quality=config.jpeg_quality, gate=ChangeGate(config.change_threshold, config.heartbeat_s),
            on_capture_lost=capture_lost,
        )  # fmt: skip
        capturer.start()
        decider = get_decider("local", config)
        gate = SafetyGate(
            decider, threshold=config.risk_threshold, timeout_s=config.risk_timeout_s, mode=config.risk_check,
            confirm=self.confirm, live=live, confirmations=job["confirm"], fast_path=config.risk_fast_path,
        )  # fmt: skip
        tasks = TaskStore(folder / f"{log.session_id}.sqlite", session=log.session_id)
        monitor = None
        try:
            brain = WidgetBrain(
                provider=get_provider(config.provider, config), decider=decider, ring=ring, executor=executor, gate=gate,
                clock=clock, telemetry=log, tasks=tasks, killswitch=stop, printer=out, cursor=cursor_position,
                config=BrainConfig(
                    max_turns=5000, max_seconds=config.max_seconds, max_tokens=config.max_tokens,
                    app_response_timeout_s=REACTION_S, dry_run=not live, draw=False,
                    rules=RULES + (f"\n{job['earlier']}\n" if job["earlier"] else ""),
                ),
            )  # fmt: skip
            brain.desktop, brain.reader = self.desktop, self.reader
            if hasattr(brain.provider, "notice"):
                brain.provider.notice = lambda text: (tell("[limited]"), executor.show(text))
            brain.did = list(job.get("did", ()))
            executor.window = self.desktop.front()[0] if live and WINDOWS else None
            if brain.did:
                brain.feedback.append(
                    f"This task broke off ({job['broke']}) after these actions: {'; '.join(brain.did[-20:])}. Look at the "
                    "screen and go on from there in a way that works. Do not do finished steps again; above all, never "
                    "send, post, buy or delete the same thing twice."
                )
            brain.heard, brain.has_session = job["heard"], job["has_session"]
            if live:
                executor.user_event_count = lambda: brain.takeovers

                def on_input(kind, keycode=None, at=None):
                    loop.call_soon_threadsafe(brain.interrupt, f"user {kind}", keycode, at or time.monotonic())

                monitor = UserInputMonitor(stop, on_user_input=on_input, on_kill=lambda: None)
                monitor.ignored = frozenset({"mouse_move"})  # the user may use the mouse meanwhile
                monitor.start()
                brain.user_idle = monitor.idle_for
                if monitor.error:
                    out(f"result: error after 0 turn(s), 0 command(s) [{monitor.error}]")
                    return 2
            brain.note_task_id = tasks.add(job["text"], activate=True).id
            brain.plan_time(job["text"])
            brain.acted = job.get("opening", False) or job.get("acted", False)
            brain.began = time.monotonic()
            self.brain = brain
            self.work = asyncio.ensure_future(brain.run(job["text"]))
            if job.get("held"):
                brain._hold = self.held = held = asyncio.Event()
                work = self.work
                loop.call_later(HELD_S, lambda: held.is_set() or work.cancel())
                tell("[held]")
            try:
                result = await self.work
            except asyncio.CancelledError:
                out("result: stopped after 0 turn(s), 0 command(s)")
                return 1
            finally:
                waiting = self.held is not None and not self.held.is_set()
                self.work = self.held = None
            self.brain = None
            broke = result.status in ("error", "stuck") and not (result.failed_model or waiting or stop.stopped)
            if broke and job.get("tries", 0) < RECOVERIES:
                out(f"taking the task up again: {result.error}")
                job.update(did=brain.did, broke=(result.error or result.status)[:200], acted=bool(brain.did))
                return AGAIN
            if result.failed_model and not job.get("bridge"):
                out(f"model error: {result.error}")
                tell(f"[why] {api_error(result.error or '')}")
            tail = f"; model claimed: {result.summary}" if result.status == "unverified" else ""
            if not tail:
                tail = f": {result.summary}" if result.summary else ""
                tail += f" [{result.error}]" if result.error else ""
            out(f"result: {result.status} after {result.turns} turn(s), {result.commands} command(s){tail}")
            return 0 if result.status in ("done", "asked", "unverified") else 1
        finally:
            self.brain = None
            if self.pointer:
                self.pointer.hide()
            executor.release_all()
            executor.give_back()
            if monitor:
                monitor.stop()
            await asyncio.to_thread(capturer.stop)
            tasks.close()
            log.close()
            if job.get("key_env"):
                os.environ.pop(job["key_env"], None)

    async def serve(self) -> None:
        threading.Thread(target=self.listen, args=(asyncio.get_running_loop(),), daemon=True).start()
        with tempfile.TemporaryDirectory(prefix="barohae_", ignore_cleanup_errors=True) as folder:
            tell("[ready]")
            while (job := await self.jobs.get()) is not None:
                try:
                    code = await self.run(job, Path(folder))
                    while code == AGAIN:
                        job.update(tries=job.get("tries", 0) + 1, held=False)
                        code = await self.run(job, Path(folder))
                except Exception as exc:
                    tell(f"[  0.000] result: error after 0 turn(s), 0 command(s) [{type(exc).__name__}: {exc}]")
                    code = 2
                tell(f"[end] {code}")


def main() -> None:
    try:
        asyncio.run(Runner().serve())
    finally:
        sys.stdout.flush()
        os._exit(0)  # the stdin thread may still be reading


if __name__ == "__main__":
    main()
