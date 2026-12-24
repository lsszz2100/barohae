"""Carries out single commands: moves the AI's arrow, borrows the mouse for a click, opens apps and keeps the focus."""

from __future__ import annotations

import asyncio
import re
import time

from . import apps
from .desktop import WINDOWS, Desktop
from .engine.act.events import OSEvent
from .engine.act.executor import INPUT_VERBS, ExecResult, Executor
from .engine.capture.displays import cursor_position
from .engine.open_links import link_error
from .pointer import Pointer, step_text
from .rules import SELF_ACTIONS

MAX_WAIT_MS = 1500
OPEN_S = 2.5  # longest wait for something just opened to come to the front
MAY_OPEN_S = 5.0  # a window that comes up this soon after such an action belongs to the task
MOUSE_BACK_S = 0.04  # some programs look where the mouse is just after the click
USER_DRAG_S = 3.0
OPENS = ("open", "click", "double", "press")
MOUSE_EVENTS = ("mouse_move", "mouse_drag", "mouse_down", "mouse_up", "scroll")
SELF = re.compile(r"barohae ([a-z-]+)")  # what the model may do to the widget itself


def tell(line: str) -> None:
    """One line to the program that owns the widget."""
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
