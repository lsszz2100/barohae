"""Listen-only OS input monitor: real user input interrupts the agent, Esc x2 kills."""

from __future__ import annotations

import threading
import time
from typing import Callable

from ..safety.killswitch import KillSwitch

ESC_KEYCODE = 0x1B


class UserInputMonitor:
    def __init__(
        self,
        killswitch: KillSwitch,
        on_user_input: Callable[[str, int | None, float], None] | None = None,
        on_kill: Callable[[], None] | None = None,
    ):
        self.killswitch = killswitch
        self.on_user_input = on_user_input
        self.on_kill = on_kill
        self.last_user_input: float | None = None
        self.user_events = 0
        self.ignored: frozenset[str] = frozenset()  # kinds that do not count as taking over
        self.error: str | None = None
        self._thread: threading.Thread | None = None
        self._ready = threading.Event()

    def handle(self, kind: str, keycode: int | None, tagged: bool, now: float | None = None) -> None:
        if tagged or kind in self.ignored:
            return
        now = time.monotonic() if now is None else now
        if kind == "key_down" and keycode == ESC_KEYCODE:
            if self.killswitch.on_escape(now) and self.on_kill:
                self.on_kill()
                return
        self.last_user_input = now
        self.user_events += 1
        if self.on_user_input:
            self.on_user_input(kind, keycode, now)

    def idle_for(self) -> float:
        if self.last_user_input is None:
            return float("inf")
        return time.monotonic() - self.last_user_input

    def _run(self) -> None:
        try:
            from .interrupt_win import run_hook

            run_hook(self)
        except Exception as exc:
            self.error = f"Windows input monitor failed: {exc}"
            if self._ready.is_set():
                self.killswitch.trigger(self.error)
            self._ready.set()

    def start(self) -> "UserInputMonitor":
        self._thread = threading.Thread(target=self._run, name="barohae-input-tap", daemon=True)
        self._thread.start()
        if not self._ready.wait(2.0):
            self.error = "input monitor startup timed out"
        return self

    def stop(self) -> None:
        from .interrupt_win import stop_hook

        stop_hook(self)
