"""The official Claude, Codex and Gemini programs, kept running so a reply starts at once.

Each one signs in by itself; Barohae never reads their tokens. They get no tools and an empty work folder.
"""

from __future__ import annotations

import base64
import io
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Callable

from PIL import Image, ImageChops

from .elements import ITEMS
from .lang import t
from .memory import Memory
from .paths import data_dir, work_dir
from .settings import KEY_ENV

NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0
PROGRAM = {"claude": "claude", "gpt": "codex", "gemini": "gemini"}
OnText = Callable[[str], None] | None

PLANNER = (
    "You are the planner of Barohae, a screen agent. The operating instructions come in the user message and stay in "
    "force for the whole session. Reply only with command lines, no prose, no tool calls and no code fences. "
    "The newest Task line is the only request to act on; earlier ones are conversation history."
)
DROPPED = (
    "The last Task was cut off: the user was still speaking. None of your commands for it ran. Forget it; only the "
    "Task below counts."
)
READY = "No task yet. Reply with: ready"
HANDOVER = (
    "Do not write commands now. In at most 12 short lines, note for yourself what the user wants, what is finished, "
    "what is left, and any facts, names and addresses you still need."
)


def known_prompt() -> str:
    """The operating instructions used last time, so a conversation can be opened with them before the first request."""
    try:
        return (data_dir() / "prompt.txt").read_text(encoding="utf-8")
    except OSError:
        return ""


def keep_prompt(system: str) -> None:
    if system != known_prompt():
        (data_dir() / "prompt.txt").write_text(system, encoding="utf-8")


def find_program(name: str) -> str:
    program = PROGRAM[name]
    path = shutil.which(program + ".cmd") or shutil.which(program + ".exe") or shutil.which(program)
    if not path:
        raise RuntimeError(t(f"{program} CLI가 설치되어 있지 않습니다.", f"The {program} CLI is not installed."))
    return path


def gemini_home() -> Path:
    """Gemini's sign-in for Barohae only, so the user's own Gemini settings stay as they are."""
    folder = data_dir() / "gemini"
    config = folder / ".gemini" / "settings.json"
    # With this setting but no sign-in, the program would open the sign-in page each time it starts.
    signed_in = (config.parent / "oauth_creds.json").exists()
    wanted = '{"security": {"auth": {"selectedType": "oauth-personal"}}}' if signed_in else "{}"
    if not config.exists() or ("oauth-personal" in config.read_text(encoding="utf-8")) != signed_in:
        config.parent.mkdir(parents=True, exist_ok=True)
        config.write_text(wanted, encoding="utf-8")
    return folder


def child_env(name: str) -> dict[str, str]:
    """No API keys: a key in the environment would silently replace the user's sign-in."""
    drop = {*KEY_ENV.values(), "GOOGLE_API_KEY", "CLAUDE_API_KEY", "ANTHROPIC_AUTH_TOKEN"}
    env = {k: v for k, v in os.environ.items() if k.upper() not in drop}
    if name == "claude":
        env["MAX_THINKING_TOKENS"] = "0"
    if name == "gemini":
        env["GEMINI_CLI_HOME"] = str(gemini_home())
        env["GEMINI_CLI_NO_RELAUNCH"] = "true"  # starts one program instead of two
    return env


def kill_tree(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    if sys.platform == "win32":
        subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True, creationflags=NO_WINDOW)
    else:
        proc.kill()


DIED = "AI 프로그램이 멈췄습니다. 다시 말씀해 주세요."
DIED_ENGLISH = "The AI program stopped. Please ask again."


def cli_error(output: str, code: int | None = 1) -> str:
    """The reason a program failed, in words the user can act on."""
    if re.search(r"API key not valid|API_KEY_INVALID", output):
        return t("API 키가 유효하지 않습니다. 설정에서 다시 등록해 주세요.", "The API key is not valid. Enter it again in the settings.")
    if re.search(r"not logged in|API key is missing|please run /login|authentication required|unauthori[sz]ed|sign in", output, re.I):
        return t("로그인이 필요합니다. 설정에서 로그인해 주세요.", "Please sign in first, in the settings.")
    errors = [line.strip() for line in output.splitlines() if re.match(r"\s*error\b", line, re.I)]
    reason = errors[-1] if errors else output.strip()[-300:]
    if re.search(r"usage limit|hit your [^.]{0,20}limit|rate limit|quota", reason, re.I):
        when = re.search(r"(?:try again at|resets?(?: at)?)\s+([^.\n]+)", reason, re.I)
        return t(
            "AI 사용 한도가 소진되었습니다. " + (f"{when[1].strip()} 이후 다시 쓰거나 " if when else "") + "다른 AI를 선택해 주세요.",
            "The usage limit of this AI is reached. " + (f"Wait until {when[1].strip()} or choose" if when else "Choose") + " another AI.",
        )
    return (reason or f"{t(DIED, DIED_ENGLISH)} ({code})")[:300]


def split_messages(messages: list[dict]) -> tuple[str, list[tuple[str, str]]]:
    """OpenAI chat messages -> (system text, parts); a part is ("text", text) or ("image/...", base64)."""
    system: list[str] = []
    parts: list[tuple[str, str]] = []
    for message in messages:
        content = message.get("content") or ""
        for item in [{"type": "text", "text": content}] if isinstance(content, str) else content:
            if item.get("type") == "text" and item.get("text"):
                if message.get("role") == "system":
                    system.append(item["text"])
                else:
                    parts.append(("text", item["text"]))
            elif item.get("type") == "image_url":
                header, _, data = item["image_url"].get("url", "").partition(",")
                if header.startswith("data:image/"):
                    parts.append((header[5:].split(";")[0], data))
    return "\n\n".join(system), parts


def same_screen(before: str, after: str) -> bool:
    """Two base64 screenshots show the same thing, apart from a few pixels of image noise."""
    if before == after:
        return True
    try:
        a, b = (Image.open(io.BytesIO(base64.b64decode(data))).convert("L") for data in (before, after))
    except (OSError, ValueError):
        return False
    if a.size != b.size:
        return False
    changed = ImageChops.difference(a, b).histogram()
    return sum(changed[24:]) < 12


class Session:
    """What one AI conversation has already been told, so nothing is sent twice."""

    FULL_LIST_EVERY = 8

    def __init__(self) -> None:
        self.system = ""
        self.turns = 0
        self.known = -1  # number of remembered tasks it has heard of; -1: none told yet
        self.screen = ""
        self.items: list[str] = []
        self.partial = 0  # lists in a row that only named changes
        self.dropped = False  # its last task was only half a sentence and was not carried out

    def _changed_items(self, text: str) -> str:
        """Replace the list of clickable items by what changed in it, when that is much shorter."""
        lines = text.split("\n")
        for i, line in enumerate(lines):
            if not line.startswith(ITEMS):
                continue
            items, before = line[len(ITEMS) :].split("; "), self.items
            new = [item for item in items if item not in set(before)]
            gone = [item for item in before if item not in set(items)]
            self.items = items
            if not before or self.partial >= self.FULL_LIST_EVERY or len(new) + len(gone) > len(items) // 2:
                self.partial = 0
                continue
            self.partial += 1
            lines[i] = "Clickable items: as listed before"
            lines[i] += f"; new: {'; '.join(new)}" if new else ""
            lines[i] += f"; gone: {'; '.join(gone)}" if gone else ""
        return "\n".join(lines)

    def parts(self, system: str, parts: list[tuple[str, str]], memory: Memory) -> list[tuple[str, str]]:
        """The message with only what is new to this conversation."""
        out: list[tuple[str, str]] = []
        if system != self.system:
            out.append(("text", f"Operating instructions:\n{system}"))
            self.system = system
        if self.dropped:
            out.append(("text", DROPPED))
            self.dropped = False
        if news := memory.news(self.known, self):
            out.append(("text", news))
        self.known = len(memory.entries)
        images = [data for kind, data in parts if kind != "text"]
        unchanged = len(images) == 1 and bool(self.screen) and same_screen(self.screen, images[0])
        for kind, data in parts:
            if kind != "text" and unchanged:
                out.append(("text", "(The screen looks exactly as in the last screenshot you were given.)"))
            else:
                out.append((kind, self._changed_items(data) if kind == "text" else data))
        if images and not unchanged:
            self.screen = images[0] if len(images) == 1 else ""
        self.turns += 1
        return out


class Process:
    """A program that talks in JSON lines."""

    def __init__(self, name: str, args: list[str]) -> None:
        self.name = name
        self.proc = subprocess.Popen(
            [find_program(name), *args], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, encoding="utf-8", errors="replace", cwd=work_dir(), env=child_env(name), creationflags=NO_WINDOW,
        )  # fmt: skip
        self.lines: queue.Queue[str | None] = queue.Queue()
        self.noise = ""
        self.writing = threading.Lock()
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self) -> None:
        assert self.proc.stdout is not None
        for line in self.proc.stdout:
            self.lines.put(line)
        self.lines.put(None)

    def alive(self) -> bool:
        return self.proc.poll() is None

    def send(self, message: dict) -> None:
        assert self.proc.stdin is not None
        try:
            with self.writing:
                self.proc.stdin.write(json.dumps(message) + "\n")
                self.proc.stdin.flush()
        except (OSError, ValueError) as exc:
            self.close()
            raise RuntimeError(f"{t(DIED, DIED_ENGLISH)} ({exc})") from None

    def receive(self, deadline: float) -> dict:
        while True:
            try:
                line = self.lines.get(timeout=max(0.01, deadline - time.monotonic()))
            except queue.Empty:
                self.close()  # a late answer must not be read as the next one
                raise RuntimeError(t("AI 응답 시간이 초과되었습니다.", "The AI took too long to answer.")) from None
            if line is None:
                raise RuntimeError(cli_error(self.noise, self.proc.wait()))
            try:
                message = json.loads(line)
            except ValueError:
                message = None
            if isinstance(message, dict):
                return message
            self.noise = (self.noise + line)[-4000:]

    def close(self) -> None:
        kill_tree(self.proc)


class ClaudeSession(Process):
    def __init__(self, model: str) -> None:
        super().__init__("claude", [
            "-p", "--model", model, "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
            "--include-partial-messages", "--strict-mcp-config", "--setting-sources", "", "--tools", "",
            "--no-session-persistence", "--disable-slash-commands", "--system-prompt", PLANNER,
        ])  # fmt: skip
        self.told = Session()

    def ask(self, content: list[dict], on_text: OnText = None, timeout: float = 60) -> str:
        self.send({"type": "user", "message": {"role": "user", "content": content}})
        deadline = time.monotonic() + timeout
        while True:
            event = self.receive(deadline)
            if event.get("type") == "stream_event" and on_text:
                delta = event["event"].get("delta") or {}
                if delta.get("type") == "text_delta":
                    on_text(delta["text"])
            elif event.get("type") == "result":
                text = str(event.get("result") or "").strip()
                if event.get("is_error"):
                    raise RuntimeError(cli_error(text))
                return text


class Claude:
    """One session remembers the conversation; a warm spare takes over between tasks when it gets long."""

    TIDY_TURNS = 12
    MAX_TURNS = 40

    def __init__(self, model: str, memory: Memory) -> None:
        self.model = model
        self.memory = memory
        self.lock = threading.Lock()
        self.current: ClaudeSession | None = None
        self.spare: ClaudeSession | None = None
        self.warming: threading.Thread | None = None
        self.notes = ""
        self.closed = False

    def warm(self) -> None:
        if self.closed or (self.spare and self.spare.alive()) or (self.warming and self.warming.is_alive()):
            return
        self.warming = threading.Thread(target=self._warm, daemon=True)
        self.warming.start()

    def _warm(self) -> None:
        session = None
        try:
            session = ClaudeSession(self.model)
            system = known_prompt()
            parts = session.told.parts(system, [("text", READY)], self.memory) if system else [("text", READY)]
            session.ask([{"type": "text", "text": text} for _, text in parts])
            self.spare = session
        except RuntimeError:
            if session:
                session.close()
        if self.closed and session:
            session.close()

    def session(self) -> Session | None:
        return self.current.told if self.current else None

    def interrupt(self) -> None:
        """End the reply being written, so the next request does not wait for it."""
        session = self.current
        if session and session.alive() and self.lock.locked():
            try:
                session.send({"type": "control_request", "request_id": "stop", "request": {"subtype": "interrupt"}})
            except RuntimeError:
                pass

    def ready(self) -> bool:
        return any(s and s.alive() for s in (self.current, self.spare))

    def tidy(self) -> None:
        """Between tasks: move a long conversation to the spare, so no request has to wait for it."""
        with self.lock:
            old, new = self.current, self.spare
            if not old or not new or not new.alive() or old.told.turns < self.TIDY_TURNS:
                return
            self.current, self.spare = new, None
        try:
            self.notes = old.ask([{"type": "text", "text": HANDOVER}], timeout=25)
        except RuntimeError:
            pass
        old.close()
        self.warm()

    def ask(self, messages: list[dict], on_text: OnText = None) -> str:
        system, parts = split_messages(messages)
        keep_prompt(system)
        with self.lock:
            session = self.current
            if session is None or not session.alive() or session.told.turns >= self.MAX_TURNS:
                if self.spare is None and self.warming:
                    self.warming.join(60)
                if session:
                    session.close()
                spare, self.spare = self.spare, None
                session = spare if spare and spare.alive() else ClaudeSession(self.model)
                self.current = session
                self.warm()
            content = [
                {"type": "text", "text": data}
                if kind == "text"
                else {"type": "image", "source": {"type": "base64", "media_type": kind, "data": data}}
                for kind, data in session.told.parts(system, parts, self.memory)
            ]
            if self.notes:
                content.insert(0, {"type": "text", "text": f"Your notes from earlier in this conversation:\n{self.notes}"})
                self.notes = ""
            return session.ask(content, on_text)

    def close(self) -> None:
        self.closed = True
        for session in (self.current, self.spare):
            if session:
                session.close()


class RpcProcess(Process):
    """JSON-RPC over stdio. Every request the program makes to us (tools, files, approvals) is refused."""

    def __init__(self, name: str, args: list[str]) -> None:
        super().__init__(name, args)
        self.ids = iter(range(1, 1 << 30))

    def request(self, method: str, params: dict, timeout: float, on_event: Callable[[dict], None] | None = None) -> dict:
        number = next(self.ids)
        self.send({"jsonrpc": "2.0", "id": number, "method": method, "params": params})
        return self.wait(lambda m: m.get("id") == number and "method" not in m, timeout, on_event)

    def wait(self, wanted: Callable[[dict], bool], timeout: float, on_event: Callable[[dict], None] | None = None) -> dict:
        deadline = time.monotonic() + timeout
        while True:
            message = self.receive(deadline)
            if wanted(message):
                if message.get("error"):
                    raise RuntimeError(cli_error(str(message["error"].get("message") or message["error"])))
                return message.get("result") or message.get("params") or {}
            if "method" in message and "id" in message:
                refusal = {"code": -32601, "message": "not allowed"}
                self.send({"jsonrpc": "2.0", "id": message["id"], "error": refusal})
            elif on_event:
                on_event(message)


class RpcAI:
    """One conversation is kept across tasks: the vendor then reads its beginning from a cache."""

    TIDY_TURNS = 16
    MAX_TURNS = 40

    def __init__(self, model: str, memory: Memory) -> None:
        self.model = model
        self.memory = memory
        self.lock = threading.Lock()
        self.process: RpcProcess | None = None
        self.talk = ""  # id of the conversation
        self.turn = ""  # id of the reply being written
        self.told = Session()

    def start(self) -> RpcProcess:
        raise NotImplementedError

    def _ensure(self) -> RpcProcess:
        if self.process is None or not self.process.alive():
            self.process, self.talk = self.start(), ""
        return self.process

    def warm(self) -> None:
        def run() -> None:
            with self.lock:
                try:
                    self._ensure()
                    self._open()
                except RuntimeError:
                    pass

        threading.Thread(target=run, daemon=True).start()

    def _open(self) -> None:
        """Start the conversation before it is needed: its first reply is the slow one."""
        if not self.talk and (system := known_prompt()):
            self._send(system, [("text", READY)], None)

    def ask(self, messages: list[dict], on_text: OnText = None) -> str:
        system, parts = split_messages(messages)
        keep_prompt(system)
        with self.lock:
            return self._send(system, parts, on_text)

    def _send(self, system: str, parts: list[tuple[str, str]], on_text: OnText) -> str:
        raise NotImplementedError

    def ready(self) -> bool:
        return self.process is not None and self.process.alive()

    def tidy(self) -> None:
        """Between tasks: leave a long conversation. The next one gets the list of what was done."""
        with self.lock:
            if self.told.turns >= self.TIDY_TURNS:
                self.talk = ""
                try:
                    self._open()
                except RuntimeError:
                    pass

    def session(self) -> Session | None:
        return self.told

    def interrupt(self) -> None:
        process, turn = self.process, self.turn
        if process and turn and process.alive():
            message = {"threadId": self.talk, "turnId": turn}
            try:
                process.send({"jsonrpc": "2.0", "id": "stop", "method": "turn/interrupt", "params": message})
            except RuntimeError:
                pass

    def close(self) -> None:
        if self.process:
            self.process.close()


class Codex(RpcAI):
    # Everything a planner does not need. Unknown names make Codex refuse to start, so they are checked first.
    OFF = {
        "shell_tool", "unified_exec", "apps", "plugins", "browser_use", "browser_use_external", "computer_use",
        "in_app_browser", "image_generation", "view_image", "multi_agent", "multi_agent_v2", "memories", "hooks",
        "goals", "sleep_tool", "tool_suggest", "web_search_request", "web_search_cached", "standalone_web_search",
        "skill_mcp_dependency_install", "request_permissions_tool",
    }  # fmt: skip

    def _query(self, *args: str) -> str:
        done = subprocess.run(
            [find_program("gpt"), *args], capture_output=True, text=True, encoding="utf-8", errors="replace",
            stdin=subprocess.DEVNULL, cwd=work_dir(), env=child_env("gpt"), creationflags=NO_WINDOW, timeout=30,
        )  # fmt: skip
        return done.stdout

    def start(self) -> RpcProcess:
        known = {line.split()[0] for line in self._query("features", "list").splitlines() if line.strip()}
        if "shell_tool" not in known:
            raise RuntimeError(t("이 Codex 버전은 안전하게 사용할 수 없습니다. Codex를 업데이트해 주세요.", "This version of Codex cannot be used safely. Please update Codex."))
        off = [arg for feature in sorted(self.OFF & known) for arg in ("--disable", feature)]
        try:
            servers = [s["name"] for s in json.loads(self._query("mcp", "list", "--json", *off))]
        except (ValueError, KeyError, TypeError):
            raise RuntimeError(t("Codex의 MCP 서버 목록을 확인하지 못했습니다.", "The MCP servers of Codex could not be listed.")) from None
        for server in servers:
            if not re.fullmatch(r"[A-Za-z0-9_-]+", server):
                raise RuntimeError(t(f"Codex MCP 서버 '{server}'를 끌 수 없습니다. 이름을 바꾸거나 해제해 주세요.", f"The Codex MCP server '{server}' cannot be switched off. Rename or remove it."))
            off += ["-c", f"mcp_servers.{server}.enabled=false"]
        process = RpcProcess("gpt", ["app-server", *off, "-c", 'web_search="disabled"'])
        client = {"name": "barohae", "title": "Barohae", "version": "1"}
        process.request("initialize", {"clientInfo": client, "capabilities": {"experimentalApi": True}}, 40)
        process.send({"jsonrpc": "2.0", "method": "initialized"})
        if not process.request("account/read", {}, 30).get("account"):
            process.close()
            raise RuntimeError(t("로그인이 필요합니다. 설정에서 로그인해 주세요.", "Please sign in first, in the settings."))
        models = {m.get("id"): m.get("isDefault") for m in process.request("model/list", {}, 20).get("data") or []}
        if models and self.model not in models:  # not offered to this account
            self.model = next((name for name, default in models.items() if default), "")
        return process

    def _send(self, system: str, parts: list[tuple[str, str]], on_text: OnText) -> str:
        text: list[str] = []
        end: dict = {}

        process = self._ensure()
        if not self.talk or self.told.turns >= self.MAX_TURNS or system != self.told.system:
            self.told = Session()
            self.told.system = system
            self.talk = process.request("thread/start", {
                "baseInstructions": f"{PLANNER}\n\n{system}", "sandbox": "read-only", "approvalPolicy": "never",
                "ephemeral": True, "cwd": str(work_dir()), "config": {"web_search": "disabled"},
                **({"model": self.model} if self.model else {}),
            }, 30)["thread"]["id"]  # fmt: skip
        thread = self.talk
        items = [
            {"type": "text", "text": data, "text_elements": []}
            if kind == "text"
            else {"type": "image", "url": f"data:{kind};base64,{data}"}
            for kind, data in self.told.parts(system, parts, self.memory)
        ]

        def on_event(message: dict) -> None:
            params = message.get("params") or {}
            if params.get("threadId") != thread:
                return
            if message["method"] == "item/agentMessage/delta":
                text.append(params.get("delta") or "")
                if on_text:
                    on_text(text[-1])
            elif message["method"] == "error" and not params.get("willRetry"):
                raise RuntimeError(cli_error(str((params.get("error") or {}).get("message"))))
            elif message["method"] == "turn/completed":
                end.update(params)

        started = process.request("turn/start", {"threadId": thread, "input": items, "effort": "low"}, 30, on_event)
        self.turn = (started.get("turn") or {}).get("id") or ""
        if not end:
            done = lambda m: m.get("method") == "turn/completed" and m["params"].get("threadId") == thread  # noqa: E731
            end.update(process.wait(done, 90, on_event))
        self.turn = ""
        turn = end.get("turn") or {}
        if turn.get("status") == "failed":
            raise RuntimeError(cli_error(str((turn.get("error") or {}).get("message"))))
        return "".join(text)


class Gemini(RpcAI):
    def start(self) -> RpcProcess:
        model = ["-m", self.model] if self.model else []
        process = RpcProcess("gemini", ["--acp", "--skip-trust", "-e", "none", *model])
        capabilities = {"fs": {"readTextFile": False, "writeTextFile": False}, "terminal": False}
        process.request("initialize", {"protocolVersion": 1, "clientCapabilities": capabilities}, 60)
        return process

    def _send(self, system: str, parts: list[tuple[str, str]], on_text: OnText) -> str:
        text: list[str] = []

        def on_event(message: dict) -> None:
            update = (message.get("params") or {}).get("update") or {}
            if update.get("sessionUpdate") == "agent_message_chunk":
                text.append((update.get("content") or {}).get("text") or "")
                if on_text:
                    on_text(text[-1])

        process = self._ensure()
        if not self.talk or self.told.turns >= self.MAX_TURNS:
            started = process.request("session/new", {"cwd": str(work_dir()), "mcpServers": []}, 60)
            self.talk, self.told = started["sessionId"], Session()
        prompt = [
            {"type": "text", "text": data} if kind == "text" else {"type": "image", "mimeType": kind, "data": data}
            for kind, data in self.told.parts(f"{PLANNER}\n\n{system}", parts, self.memory)
        ]
        process.request("session/prompt", {"sessionId": self.talk, "prompt": prompt}, 90, on_event)
        return "".join(text)


# Usable, but an installed program that is not the latest leaves them out of its list.
NEW_CLAUDE = [
    {"id": "claude-sonnet-5-6", "name": "Sonnet 5.6"},
    {"id": "claude-opus-5-6", "name": "Opus 5.6"},
]


class GeminiSignIn:
    """Google's sign-in page in the browser, without a console window. Used like a running program."""

    def __init__(self) -> None:
        self.process: RpcProcess | None = None
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def _run(self) -> None:
        try:
            self.process = Gemini("", Memory()).start()
            self.process.request("authenticate", {"methodId": "oauth-personal"}, 300)
        except RuntimeError:
            pass  # the caller looks at the sign-in itself
        finally:
            if self.process:
                self.process.close()

    def poll(self) -> int | None:
        return None if self.thread.is_alive() else 0

    def close(self) -> None:
        if self.process:
            self.process.close()


def list_models(name: str) -> list[dict]:
    """The models this sign-in may use: [{"id", "name"}]."""
    if name == "claude":
        session = ClaudeSession("sonnet")
        try:
            session.send({"type": "control_request", "request_id": "models", "request": {"subtype": "initialize"}})
            deadline = time.monotonic() + 25
            while (event := session.receive(deadline)).get("type") != "control_response":
                pass
            found = ((event.get("response") or {}).get("response") or {}).get("models") or []
            listed = [{"id": m["value"], "name": m.get("displayName")} for m in found if m.get("value") != "default"]
            known = {m.get("resolvedModel") or m["value"] for m in found}
            return [m for m in NEW_CLAUDE if m["id"] not in known] + listed
        finally:
            session.close()
    ai = KINDS[name]("", Memory())
    process = ai.start()
    try:
        if name == "gpt":
            found = process.request("model/list", {}, 20).get("data") or []
            return [{"id": m["id"], "name": m.get("displayName")} for m in found]
        opened = process.request("session/new", {"cwd": str(work_dir()), "mcpServers": []}, 40)
        found = (opened.get("models") or {}).get("availableModels") or []
        return [{"id": m["modelId"], "name": m.get("name")} for m in found]
    finally:
        process.close()


KINDS = {"claude": Claude, "gpt": Codex, "gemini": Gemini}


def ask_again(ai, messages: list[dict], on_text: OnText) -> str:
    """Ask; when the program had died and said nothing yet, start it afresh and ask once more."""
    heard = False

    def listen(piece: str) -> None:
        nonlocal heard
        heard = True
        on_text(piece)

    try:
        return ai.ask(messages, listen)
    except RuntimeError as exc:
        if heard or not str(exc).startswith((DIED, DIED_ENGLISH)) or getattr(ai, "closed", False):
            raise
        return ai.ask(messages, listen)


class CliAIs:
    """The program in use. Choosing another AI or model stops the old one."""

    def __init__(self, memory: Memory) -> None:
        self.memory = memory
        self.lock = threading.Lock()
        self.current: tuple[str, str] | None = None
        self.ai: Claude | Codex | Gemini | None = None

    def use(self, name: str, model: str):
        with self.lock:
            if self.current != (name, model):
                if self.ai:
                    self.ai.close()
                self.ai, self.current = KINDS[name](model, self.memory), (name, model)
                self.ai.warm()
            return self.ai

    def close(self) -> None:
        with self.lock:
            if self.ai:
                self.ai.close()
            self.ai = self.current = None
