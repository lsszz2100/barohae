"""The local web server behind the widget. It listens on this computer only."""

from __future__ import annotations

import hmac
import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse
from urllib.request import Request, urlopen

from . import connections
from .cli_ai import ask_again
from .desktop import WINDOWS, Desktop
from .lang import LANGUAGES, t, use
from .paths import local_key
from .settings import AIS, METHODS, MODEL_NAME, Settings
from .tasks import DONE, Tasks, log_error

HOST = "127.0.0.1"
PORT = int(os.environ.get("BAROHAE_PORT", "8766"))
UI = Path(__file__).parent / "ui"
FILES = {
    "/": ("widget.html", "text/html; charset=utf-8"),
    "/widget": ("widget.html", "text/html; charset=utf-8"),
    "/icon.png": ("icon.png", "image/png"),
    "/favicon.ico": ("icon.ico", "image/x-icon"),
}
ACTIONS = {
    "run", "stop", "confirm", "options", "connect", "login", "models", "forget", "glance", "draft", "step", "window",
}  # fmt: skip
KEY_HEADER = "X-Barohae-Key"
MAX_BODY = 30 * 1024 * 1024
CSP = (
    "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src 'self' data:; "
    "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
)


class Refused(Exception):
    """A request that cannot be done; the text is for the user."""


class App:
    def __init__(self, port: int = PORT) -> None:
        self.url = f"http://{HOST}:{port}"
        self.hosts = {f"{HOST}:{port}", f"localhost:{port}"}
        self.key = local_key()
        self.signing: object = None  # the sign-in that is open
        self.settings = Settings()
        self.desktop = Desktop()
        self.desktop.pinned, self.desktop.keeps_top = self.settings.pinned, True
        self.desktop.pin_place = self.settings.place
        self.tasks = Tasks(self.settings, self.desktop, f"{self.url}/v1")
        self.quit = threading.Event()

    def show(self) -> bool:
        return WINDOWS and self.desktop.open_widget(f"{self.url}/widget?key={self.key}&lang={self.settings.language}")

    def _ai(self, body: dict) -> str:
        if body.get("ai") not in AIS:
            raise Refused(t("Claude, GPT, Gemini 중에서 선택해 주세요.", "Choose Claude, GPT or Gemini."))
        return body["ai"]

    def run(self, body: dict) -> dict:
        texts = [str(body.get("text") or "").strip()]
        if not texts[0]:
            raise Refused(t("할 일을 말하거나 입력해 주세요.", "Say or type what to do."))
        others = body.get("others")
        texts += [str(t).strip() for t in others[:4] if str(t).strip()] if isinstance(others, list) else []
        return {"id": self.tasks.start([t[:4000] for t in texts], live=body.get("preview") is not True)}

    def stop(self, body: dict) -> dict:
        self.tasks.stop()
        return {}

    def glance(self, body: dict) -> dict:
        self.tasks.glance()
        return {}

    def draft(self, body: dict) -> dict:
        """What the user said so far: let the AI think about it, but do nothing. Empty text: forget it."""
        text = str(body.get("text") or "").strip()[:4000]
        number = self.tasks.draft(text, live=body.get("preview") is not True)
        return {"id": max(number, 0), "done": number == DONE}

    def step(self, body: dict) -> dict:
        text = body.get("text")
        if not isinstance(text, str) or not text.strip() or len(text) > 2000:
            raise Refused(t("할 일을 말해 주세요.", "Say what to do."))
        return {"id": self.tasks.take_step(text.strip(), live=body.get("preview") is not True)}

    def confirm(self, body: dict) -> dict:
        self.tasks.answer(body.get("id"), body.get("answer") is True)
        return {}

    def options(self, body: dict) -> dict:
        if "ai" in body:
            self.settings.active = self._ai(body)
        if "confirm" in body:
            self.settings.confirm = body["confirm"] is True
        if body.get("language") in LANGUAGES:
            self.settings.language = body["language"]
            use(self.settings.language)
        self.settings.save()
        threading.Thread(target=self.tasks.warm, daemon=True).start()
        self.tasks.bump()
        return self.settings.public()

    def connect(self, body: dict) -> dict:
        """Check a sign-in or a key first, and save and use it only when it works."""
        name, method = self._ai(body), body.get("method")
        model = str(body.get("model") or "").strip()
        key = str(body.get("key") or "").strip()
        if method not in METHODS or (model and not MODEL_NAME.match(model)):
            raise Refused(t("모델 이름을 확인해 주세요.", "Check the name of the model."))
        if method == "api":
            used = key or self.settings.key(name)
            if not used:
                raise Refused(t("API 키를 입력해 주세요.", "Enter an API key."))
            problem = connections.check_key(name, used, model or self.settings.model(name, "api"))
        else:
            problem = connections.check_cli(name)
        if problem:
            raise Refused(problem)
        self.settings.update(name, method, model, key if method == "api" else "")
        return self.options({"ai": name})

    def models(self, body: dict) -> dict:
        name, method = self._ai(body), body.get("method")
        if method not in METHODS:
            raise Refused(t("연결 방법을 선택해 주세요.", "Choose how to connect."))
        key = str(body.get("key") or "").strip() or (self.settings.key(name) if method == "api" else "")
        if method == "api" and not key:
            return {"models": []}
        return {"models": connections.models(name, method, key)}

    def login(self, body: dict) -> dict:
        """Open the sign-in page; once the user has signed in there, the AI is used without another click."""
        name = self._ai(body)
        if not connections.check_cli(name):
            self._signed_in(name)
            return {"done": True}
        if self.signing:
            connections.end(self.signing)  # only one sign-in page at a time
        window = self.signing = connections.login(name)
        self.tasks.login = {"ai": name, "state": "waiting", "text": ""}

        def wait() -> None:
            problem = connections.wait_for_login(name, window)
            if (self.tasks.login or {}).get("ai") != name:
                return  # the user has moved on to another AI
            if self.signing is not window:
                return  # or has opened the page once more
            self.signing = None
            if not problem:
                self._signed_in(name)
            self.tasks.login = {"ai": name, "state": "failed" if problem else "ok", "text": problem}
            self.tasks.bump()

        threading.Thread(target=wait, daemon=True).start()
        return {"done": False}

    def _signed_in(self, name: str) -> None:
        saved = self.settings.ai[name]["models"].get("cli", "")
        self.settings.update(name, "cli", saved)
        self.options({"ai": name})

    def forget(self, body: dict) -> dict:
        self.settings.forget_key(self._ai(body))
        return self.options({})

    def window(self, body: dict) -> dict:
        action = body.get("action")
        if action == "drag":
            self.desktop.drag()
        elif action == "minimize":
            self.desktop.minimize()
        elif action in ("panel", "settings"):
            self.desktop.arrange(action)
        elif action == "fit":
            height = body.get("height")
            if type(height) is int:
                self.desktop.fit(height)
        elif action == "pin":
            self.settings.pinned = body.get("on") is True
            self.settings.place = self.desktop.pin(self.settings.pinned)
            self.settings.save()
            self.tasks.bump()
        elif action == "show":
            if not self.show():
                raise Refused(t("위젯을 열지 못했습니다.", "The widget could not be opened."))
        elif action == "quit":
            self.desktop.close_widget()
            self.quit.set()
        return {}


class Handler(BaseHTTPRequestHandler):
    app: App
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args) -> None:  # noqa: A002
        return

    def _send(self, status: int, body: bytes, kind: str = "application/json; charset=utf-8") -> None:
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Content-Security-Policy", CSP)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status: int, data: dict) -> None:
        self._send(status, json.dumps(data, ensure_ascii=False).encode())

    def _allowed(self) -> bool:
        """Neither another website nor another account on this PC may drive the computer. Browsers name the calling site in
        Origin; the widget knows the key from its address."""
        origin = self.headers.get("Origin")
        if self.headers.get("Host") in self.app.hosts and (
            origin is None or origin.removeprefix("http://") in self.app.hosts
        ):
            given = self.headers.get(KEY_HEADER) or ""
            if not self.path.startswith("/api/") or hmac.compare_digest(given.encode(), self.app.key.encode()):
                return True
        self.close_connection = True
        length = self.headers.get("Content-Length") or "0"
        if length.isdigit() and int(length) <= 65536:
            self.rfile.read(int(length))  # closing with unread data would cut off the answer
        self._json(403, {"error": t("허용되지 않은 요청입니다.", "This request is not allowed.")})
        return False

    def _body(self) -> dict | None:
        length = self.headers.get("Content-Length") or "0"
        kind = (self.headers.get("Content-Type") or "").split(";")[0]
        try:
            if not length.isdigit() or int(length) > MAX_BODY or kind != "application/json":
                raise ValueError
            body = json.loads(self.rfile.read(int(length)) or b"{}")
            if isinstance(body, dict):
                return body
        except ValueError:
            pass
        self.close_connection = True
        self._json(400, {"error": t("잘못된 요청입니다.", "This request is not valid.")})
        return None

    def do_GET(self) -> None:
        if not self._allowed():
            return
        url = urlparse(self.path)
        if url.path in FILES:
            name, kind = FILES[url.path]
            self._send(200, (UI / name).read_bytes(), kind)
        elif url.path == "/api/status":
            since = parse_qs(url.query).get("since", ["-1"])[0]
            known = int(since) if since.lstrip("-").isdigit() else -1
            self._json(200, self.app.tasks.status(known, 20 if known >= 0 else 0))
        elif url.path == "/api/settings":
            self._json(200, self.app.settings.public())
        else:
            self._json(404, {"error": "not found"})

    def do_POST(self) -> None:
        if not self._allowed():
            return
        body = self._body()
        if body is None:
            return
        path = urlparse(self.path).path
        if path == "/v1/chat/completions":
            self._complete(body)
            return
        action = path.removeprefix("/api/")
        if path == action or action not in ACTIONS:
            self._json(404, {"error": "not found"})
            return
        try:
            self._json(200, getattr(self.app, action)(body))
        except (Refused, RuntimeError, OSError) as exc:
            self._json(400, {"error": str(exc)})

    def _complete(self, body: dict) -> None:
        """The runner's requests to the signed-in AI, passed on line by line so each command runs at once."""
        given = (self.headers.get("Authorization") or "").removeprefix("Bearer ")
        ai = self.app.tasks.ais.ai
        if not hmac.compare_digest(given.encode(), self.app.tasks.token.encode()) or ai is None:
            self._json(401, {"error": {"message": "not allowed"}})
            return
        started = gone = False
        pending = ""
        self.close_connection = True
        number = self.app.tasks.id

        def send(content: str | None, finish: str | None = None) -> None:
            nonlocal started, gone
            if gone:
                return  # stopped: the rest of the reply is still read, to keep the session in step
            try:
                if not started:
                    started = True
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                    self.send_header("Connection", "close")
                    self.end_headers()
                choice = {"index": 0, "delta": {"content": content} if content else {}, "finish_reason": finish}
                chunk = {"id": "1", "object": "chat.completion.chunk", "choices": [choice]}
                self.wfile.write(f"data: {json.dumps(chunk, ensure_ascii=False)}\n\n".encode())
                self.wfile.flush()
            except OSError:
                gone = True

        def on_text(piece: str) -> None:
            nonlocal pending
            *lines, pending = (pending + piece).split("\n")
            for line in lines:
                if line.strip() and not line.startswith("```"):
                    send(line + "\n")

        try:
            whole = ask_again(ai, body.get("messages") or [], on_text)
        except (RuntimeError, KeyError) as exc:
            log_error(f"{type(ai).__name__} {ai.model}: {exc}")
            self.app.tasks.fail(str(exc), number)
            if not started:
                self._json(500, {"error": {"message": str(exc)}})
            return
        if not started and not pending:
            pending = whole
        on_text("\n")
        send(None, "stop")
        if not gone:
            self.wfile.write(b"data: [DONE]\n\n")


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False


def show_running() -> bool:
    """Barohae is already on: only show its widget."""
    headers = {"Content-Type": "application/json", KEY_HEADER: local_key()}
    try:
        urlopen(Request(f"http://{HOST}:{PORT}/api/window", b'{"action": "show"}', headers), timeout=20).close()
        return True
    except OSError:
        return False


def main() -> None:
    if show_running():
        return
    app = App()
    server = Server((HOST, PORT), type("AppHandler", (Handler,), {"app": app}))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    app.tasks.warm()
    if "--no-widget" not in sys.argv:
        app.show()
    try:
        while not app.quit.wait(0.5):
            pass
        time.sleep(0.2)
    except KeyboardInterrupt:
        pass
    finally:
        server.shutdown()
        server.server_close()
        app.tasks.close()
