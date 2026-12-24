"""The process that looks at the screen and acts. It stays loaded and takes one task after another.

stdin, one JSON object per line:
  {"run": {...}}              start a task (see Job)
  {"answer": true, "id": 1}   reply to a "[confirm] {...}" line
  {"note": "..."}             what the user says while the task runs; "[note] ..." confirms it was taken
  {"stop": true}              stop now
  {"glance": 1, "window": 2}  look at this display and window now: a request is being spoken
stdout: the engine's log, then "[end] <code>" when a task is over and the next one can start.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
import threading
import time
from dataclasses import replace
from pathlib import Path

from .desktop import WINDOWS, Desktop
from .elements import ITEMS, ScreenReader, lines
from .engine.act.backend import make_input_backend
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
from .rules import RULES

CONFIRM_S = 600
AFTER_ANSWER_S = 1.0
MAX_WAIT_MS = 600
FPS = 8.0
REACTION_S = 1.0
GLANCE_S = 1.5  # how old a look taken while the user was speaking may be
STOP_S = 0.25  # time to end by itself before a waiting model call is cut off


def tell(line: str) -> None:
    print(line, flush=True)


class WidgetExecutor(Executor):
    """Adds `open "https://..."` and keeps keys out of the widget."""

    desktop: Desktop

    async def execute(self, cmd, frame):
        if not self.live or not WINDOWS:
            return await super().execute(cmd, frame)
        if cmd.verb == "open":
            result = ExecResult(cmd)
            url = cmd.args["text"]
            if not url.startswith(("https://", "http://")):
                result.error = "open takes only a web address; for an app press win, type its name and press return"
            else:
                result.error = link_error(url)
            if not result.error:
                await asyncio.to_thread(self.desktop.launch, url=url)
                result.injected = True
            result.posted_t = self.clock.now()
            return result
        if cmd.verb == "wait":
            cmd.args["ms"] = min(cmd.args["ms"], MAX_WAIT_MS)
        elif cmd.verb in INPUT_VERBS:
            await asyncio.to_thread(self.desktop.focus_target)
        return await super().execute(cmd, frame)


class WidgetBrain(Brain):
    desktop: Desktop
    reader: ScreenReader | None = None
    heard: list[str] = []
    has_session = False
    told = False
    last_move = 0.0

    def interrupt(self, reason="user input", keycode=None, at=None):
        """Using the widget, or nudging the mouse while the model still thinks, is not a takeover."""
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
            if found:
                self.hints.append(ITEMS + "; ".join(found))
        self.private_hints = list(self.hints)
        return await super()._turn(turn)

    def take_note(self, text: str) -> None:
        """The user said something while the task runs: plan again with it, keep the task going."""
        line = " ".join(text.split())
        tell(f"[note] {line}")
        self.task = f"{self.task} | The user then said: {line}"
        self.feedback.append(
            f"The user just said: {line!r}. If it changes the task, do that instead. If it is a question, answer it "
            "with one short say line and go on with the task in the same reply; answering is not finishing, so write "
            "done only when the earlier request is finished too, unless the user dropped it."
        )
        self.interrupt("needs_replan")


class Runner:
    def __init__(self) -> None:
        self.desktop = Desktop()
        self.reader = ScreenReader() if WINDOWS else None
        self.jobs: asyncio.Queue[dict | None] = asyncio.Queue()
        self.answers: asyncio.Queue[dict] = asyncio.Queue()
        self.brain: WidgetBrain | None = None
        self.stop: KillSwitch | None = None
        self.work: asyncio.Future | None = None
        self.questions = 0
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
        executor.desktop = self.desktop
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
            brain.heard, brain.has_session = job["heard"], job["has_session"]
            if live:
                executor.user_event_count = lambda: brain.takeovers

                def on_input(kind, keycode=None, at=None):
                    loop.call_soon_threadsafe(brain.interrupt, f"user {kind}", keycode, at or time.monotonic())

                monitor = UserInputMonitor(stop, on_user_input=on_input, on_kill=lambda: None).start()
                brain.user_idle = monitor.idle_for
                if monitor.error:
                    out(f"result: error after 0 turn(s), 0 command(s) [{monitor.error}]")
                    return 2
            brain.note_task_id = tasks.add(job["text"], activate=True).id
            self.brain = brain
            self.work = asyncio.ensure_future(brain.run(job["text"]))
            try:
                result = await self.work
            except asyncio.CancelledError:
                out("result: stopped after 0 turn(s), 0 command(s)")
                return 1
            finally:
                self.work = None
            self.brain = None
            tail = f"; model claimed: {result.summary}" if result.status == "unverified" else ""
            if not tail:
                tail = f": {result.summary}" if result.summary else ""
                tail += f" [{result.error}]" if result.error else ""
            out(f"result: {result.status} after {result.turns} turn(s), {result.commands} command(s){tail}")
            return 0 if result.status in ("done", "asked", "unverified") else 1
        finally:
            self.brain = None
            executor.release_all()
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
