"""Runs the user's requests one at a time and keeps what the widget shows."""

from __future__ import annotations

import json
import os
import re
import secrets
import subprocess
import sys
import threading

from . import instant
from .cli_ai import NO_WINDOW, CliAIs, kill_tree
from .desktop import WINDOWS, Desktop
from .memory import Entry, Memory
from .settings import API_VENDOR, KEY_ENV, Settings

TASK_S = 30 * 60
MAX_TASK_S = 8 * 3600
_LOG = r"\[\s*[\d.]+\]\s+"


def task_seconds(text: str) -> int:
    """Time limit for a request; "15분 동안" and "2시간" get that long plus some slack."""
    asked = sum(int(n) * (3600 if unit == "시간" else 60) for n, unit in re.findall(r"(\d+)\s*(시간|분)", text))
    return min(MAX_TASK_S, max(TASK_S, asked + 300))


class Reply:
    """What to show and speak for a run: what the model said, its summary, or why it failed."""

    def __init__(self) -> None:
        self.text = ""
        self.fresh = False  # said in the last turn, so it is the answer itself
        self.ended = False

    def feed(self, line: str, ai_error: str = "") -> None:
        if line.startswith("[note] "):
            self.text = ""
        elif re.match(_LOG + r"turn \d+:", line):
            self.fresh = False
        elif m := re.match(_LOG + r'say:\s+"(.*)"$', line):
            self.text, self.fresh = m[1], True
        elif m := re.match(_LOG + r"result: (\w+) after \d+ turn\(s\), \d+ command\(s\)(.*)$", line):
            self.ended = True
            status, rest = m[1], m[2]
            summary = rest.lstrip(":; ").partition(" [")[0]
            if status in ("done", "asked"):
                if not self.fresh:
                    self.text = summary if summary not in ("", "done") else self.text or "완료했습니다."
            elif status == "unverified":
                claimed = rest.partition("model claimed:")[2].strip()
                self.text = self.text or claimed or "실행했지만 결과를 확인하지 못했습니다."
            elif status == "stopped":
                self.text = "멈췄습니다."
            elif ai_error:
                self.text = ai_error
            elif status == "timeout":
                self.text = "시간 안에 끝내지 못했습니다."
            else:
                self.text = f"작업을 끝내지 못했습니다. {rest.lstrip(':; ')}".strip()[:300]


class Worker:
    """One loaded runner process."""

    def __init__(self, on_line) -> None:
        env = dict(os.environ, PYTHONUTF8="1", PYTHONUNBUFFERED="1")
        for name in KEY_ENV.values():
            env.pop(name, None)
        self.proc = subprocess.Popen(
            [sys.executable, "-m", "barohae.runner"], env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace", creationflags=NO_WINDOW,
        )  # fmt: skip
        self.ready = threading.Event()
        self.on_line = on_line
        self.lock = threading.Lock()
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self) -> None:
        assert self.proc.stdout is not None
        for line in self.proc.stdout:
            line = line.rstrip("\n")
            if line == "[ready]" or line.startswith("[end]"):
                self.ready.set()
            self.on_line(self, line)
        self.on_line(self, "[exit]")

    def alive(self) -> bool:
        return self.proc.poll() is None

    def tell(self, message: dict) -> bool:
        try:
            assert self.proc.stdin is not None
            with self.lock:
                self.proc.stdin.write(json.dumps(message) + "\n")
                self.proc.stdin.flush()
            return True
        except (OSError, ValueError):
            return False


class Tasks:
    def __init__(self, settings: Settings, desktop: Desktop, bridge: str) -> None:
        self.settings = settings
        self.desktop = desktop
        self.bridge = bridge
        self.token = secrets.token_urlsafe(24)  # only our own runner may use the signed-in AI
        self.memory = Memory()
        self.ais = CliAIs(self.memory)
        self.changed = threading.Condition()
        self.one = threading.Lock()  # one start or stop at a time
        self.warming = threading.Lock()
        self.version = 0
        self.id = 0
        self.running = False
        self.stopping = False
        self.question: dict | None = None
        self.reply = Reply()
        self.entry = Entry("")
        self.ai_error = ""
        self.late = ""  # said while a task ran and not yet taken by it
        self.worker: Worker | None = None
        self.spare: Worker | None = None

    def warm(self) -> None:
        """Have two loaded runners (one is a spare for after a forced stop) and the AI's program running."""
        with self.warming:
            if self.settings.method(self.settings.active) == "cli":
                self.ais.use(self.settings.active, self.settings.model(self.settings.active))
            else:
                self.ais.close()
            if WINDOWS:
                if not self.worker or not self.worker.alive():
                    self.worker, self.spare = self.spare or Worker(self._line), None
                if not self.spare or not self.spare.alive():
                    self.spare = Worker(self._line)

    def bump(self) -> None:
        with self.changed:
            self.version += 1
            self.changed.notify_all()

    def status(self, since: int = -1, wait: float = 0) -> dict:
        with self.changed:
            self.changed.wait_for(lambda: self.version != since, wait)
            return {
                "version": self.version,
                "id": self.id,
                "running": self.running,
                "reply": self.reply.text or self.ai_error,
                "confirm": self.question,
                "ready": self.ready(),
                "ai": self.settings.active,
                "pinned": self.desktop.pinned,
            }

    def ready(self) -> bool:
        return self.settings.method(self.settings.active) == "api" or bool(self.ais.ai and self.ais.ai.ready())

    def fail(self, reason: str, number: int) -> None:
        """The AI could not answer task `number`. Say it now, not after the engine's own retry."""
        if number != self.id or not self.running or self.stopping:
            return
        self.ai_error = reason
        self.bump()

    def _line(self, worker: Worker, line: str) -> None:
        if worker is not self.worker or not self.running:
            return
        if os.environ.get("BAROHAE_LOG") == "1":
            print(line, flush=True)
        if line.startswith("[confirm] "):
            self.question = json.loads(line[10:])
        elif line.startswith("[note] "):
            self.late = ""
            self.entry.asked += f" / {line[7:]}"
            self.reply.feed(line)
        elif line.startswith("[confirm-done]"):
            self.question = None
        elif line.startswith(("[end]", "[exit]")):
            self._finish()
        else:
            if m := re.match(_LOG + r"cmd [\d.]+\s+(?!say |done |wait |note )(.+)$", line):
                self.entry.actions = [*self.entry.actions[-20:], m[1]]
            before = self.reply.text
            self.reply.feed(line, self.ai_error)
            if self.reply.text == before:
                return
        self.bump()

    def _finish(self) -> None:
        if self.stopping:
            self.reply.text = "멈췄습니다."
        elif not self.reply.ended:
            self.reply.text = self.ai_error or "작업이 도중에 끊겼습니다. 다시 말씀해 주세요."
        self.running, self.stopping, self.question = False, False, None
        self._remember()
        late, self.late = self.late, ""
        if late:  # the task had just ended: it is a new request
            threading.Thread(target=self.start, args=([late],), daemon=True).start()
        else:
            threading.Thread(target=self._between, daemon=True).start()

    def _between(self) -> None:
        self.warm()
        if self.ais.ai:
            self.ais.ai.tidy()

    def _begin(self, text: str) -> None:
        self.id += 1
        self.entry, self.reply, self.ai_error, self.question = Entry(text), Reply(), "", None

    def _remember(self) -> None:
        self.entry.result = self.reply.text
        if self.entry.by is not None and self.ais.ai:
            self.entry.by = self.ais.ai.session()
        self.memory.add(self.entry)

    def start(self, texts: list[str], live: bool = True) -> int:
        with self.one:
            if self.running and live and self.worker:
                self.late = texts[0]
                self.worker.tell({"note": texts[0]})
                self.bump()
                return self.id
            text, todo = instant.pick(texts, self.desktop.front_exe()) if live and WINDOWS else (texts[0], None)
            self._begin(text)
            if todo:
                self._instant(todo)
            else:
                self._run(text, live, [t for t in texts if t != text][:2])
            self.bump()
            return self.id

    def _instant(self, todo: instant.Instant) -> None:
        try:
            if todo.keys:
                self.desktop.press(todo.keys)
            else:
                self.desktop.launch(url=todo.url, browser=todo.browser, app=todo.app)
            self.reply.text = todo.reply
        except (OSError, RuntimeError) as exc:
            self.reply.text = str(exc)
        self._remember()

    def _run(self, text: str, live: bool, heard: list[str]) -> None:
        name = self.settings.active
        method, model = self.settings.method(name), self.settings.model(name)
        job = {
            "text": text, "live": live, "seconds": task_seconds(text), "confirm": self.settings.confirm,
            "display": self.desktop.target_display(),
        }  # fmt: skip
        if method == "api":
            key = self.settings.key(name)
            if not key:
                self.reply.text = "저장된 API 키가 없습니다. 설정에서 등록해 주세요."
                return
            job.update(provider=f"{API_VENDOR[name]}:{model}", key_env=KEY_ENV[name], key=key)
        else:
            job.update(
                provider=f"openai-compatible:{name}", bridge=self.bridge, key_env="OPENAI_COMPATIBLE_API_KEY",
                key=self.token,
            )  # fmt: skip
        job["has_session"] = method == "cli"
        job["earlier"] = "" if method == "cli" else self.memory.text()  # a session tracks what it was told itself
        job["heard"] = heard
        self.entry.by = self if method == "cli" else None  # becomes the session itself when the task ends
        if live:
            self.desktop.focus_target()
        if not self.worker or not self.worker.alive():
            self.warm()
        self.running = True
        if not self.worker or not self.worker.tell({"run": job}):
            self.running, self.reply.text = False, "실행하지 못했습니다. 다시 말씀해 주세요."

    def glance(self) -> None:
        """The user started to speak or type: look at the screen now, so the request does not have to wait for it."""
        if self.worker and not self.running:
            self.worker.tell({"glance": self.desktop.target_display(), "window": self.desktop.target})

    def answer(self, number: int, ok: bool) -> None:
        asked, self.question = self.question, None
        if asked and asked["id"] == number and self.worker:
            self.desktop.focus_target()
            self.worker.tell({"id": number, "answer": ok})
        self.bump()

    def stop(self) -> None:
        """Ask the runner to stop, which lets go of held keys; if it hangs, end it and use the spare."""
        with self.one:
            worker = self.worker
            if not self.running or not worker:
                return
            self.late, self.stopping = "", True
            worker.ready.clear()
            worker.tell({"stop": True})
            if self.ais.ai:
                self.ais.ai.interrupt()
            if not worker.ready.wait(1.2):
                self.worker = None
                kill_tree(worker.proc)
            if self.running:
                self._finish()
            self.bump()

    def close(self) -> None:
        self.ais.close()
        for worker in (self.worker, self.spare):
            if worker:
                kill_tree(worker.proc)
