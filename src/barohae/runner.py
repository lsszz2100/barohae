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

from .desktop import WINDOWS, Desktop
from .elements import ScreenReader
from .engine.act.backend import make_input_backend
from .engine.act.interrupt import UserInputMonitor
from .engine.brain import BrainConfig, Printer
from .engine.capture.backends import make_backend
from .engine.capture.capturer import Capturer
from .engine.capture.displays import cursor_position, pick_display
from .engine.capture.gate import ChangeGate, encode_jpeg
from .engine.capture.ring import FrameRing
from .engine.clock import SessionClock
from .engine.commands import describe_command
from .engine.config import Config
from .engine.decide import get_decider
from .engine.providers import get_provider
from .engine.safety import KillSwitch, SafetyGate
from .engine.safety.gate import CLOSE_REASON
from .engine.tasks import TaskStore
from .engine.telemetry import Telemetry
from .engine.types import Frame
from .executor import WidgetExecutor, tell
from .lang import t, use
from .paths import data_dir
from .planner import GLANCE_S, WidgetBrain
from .pointer import Pointer
from .rules import RULES

AGAIN = -1  # the task broke off and is taken up again
RECOVERIES = 2  # times that happens at most
CONFIRM_S = 600
HELD_S = 15  # a held task that never gets its go is dropped
STOP_S = 0.25  # time to end by itself before a waiting model call is cut off
REACTION_S = 1.0
FPS = 8.0


def api_error(error: str) -> str:
    """Why the vendor did not answer, in words the user can act on."""
    if re.search(r"HTTP 429|RESOURCE_EXHAUSTED", error):
        return t("이 API 키의 사용 한도가 찼습니다. 잠시 후 다시 시도하거나 설정에서 다른 모델이나 AI를 선택해 주세요.", "This API key has reached its usage limit. Try again later, or choose another model or AI in the settings.")
    if re.search(r"HTTP 40[13]|API key not valid", error):
        return t("API 키가 거절됐습니다. 설정에서 키를 다시 확인해 주세요.", "The API key was refused. Check it in the settings.")
    if "HTTP 404" in error:
        return t("이 키로는 선택한 모델을 쓸 수 없습니다. 설정에서 다른 모델을 골라 주세요.", "This key cannot use the chosen model. Choose another one in the settings.")
    if re.search(r"HTTP 5\d\d", error):
        return t("AI 서버가 바빠서 답하지 못했습니다. 잠시 후 다시 말씀해 주세요.", "The AI server is busy. Please ask again in a moment.")
    return t("AI가 답하지 못했습니다. 인터넷 연결을 확인하고 다시 말씀해 주세요.", "The AI did not answer. Check the internet connection and ask again.")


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
        self.notes: list[str] = []  # said while the task was still starting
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
            self.notes.clear()
            self.jobs.put_nowait(message["run"])
        elif "glance" in message and not self.brain:
            if self.reader:
                self.reader.glance(message["window"])
            asyncio.get_running_loop().run_in_executor(None, self.glance, message["glance"])
        elif "go" in message and self.brain:
            self.brain.began = time.monotonic()
            if self.held:
                self.held.set()
                self.brain.executor.show(t("생각 중…", "Thinking…"))
        elif "stop" in message and self.work:
            asyncio.get_running_loop().call_later(STOP_S, self.work.cancel)
        elif "answer" in message:
            self.answers.put_nowait(message)
        elif "note" in message:
            if self.brain:
                self.brain.take_note(message["note"])
            else:
                self.notes.append(message["note"])

    def take_notes(self) -> None:
        while self.notes and self.brain:
            self.brain.take_note(self.notes.pop(0))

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
        use(job.get("language", "ko"))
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
        display = pick_display(config.display)
        capturer = Capturer(
            make_backend(), display, clock, ring, fps=config.fps, max_edge=config.max_edge,
            jpeg_quality=config.jpeg_quality,
            gate=ChangeGate(config.change_threshold, config.heartbeat_s, lambda: self.desktop.widget_area(display)),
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
            loop.call_soon(self.take_notes)  # once the task has begun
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
                job.update(text=brain.task, did=brain.did, broke=(result.error or result.status)[:200], acted=bool(brain.did))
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
