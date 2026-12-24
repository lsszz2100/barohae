"""Signing in to the AIs and checking that a sign-in or an API key really works."""

from __future__ import annotations

import json
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request

from .cli_ai import NO_WINDOW, GeminiSignIn, child_env, cli_error, find_program, gemini_home, kill_tree, list_models
from .lang import t
from .paths import work_dir
from .settings import MODEL_NAME

LOGIN = {"claude": ["auth", "login"], "gpt": ["login"]}
MODELS_URL = {
    "claude": "https://api.anthropic.com/v1/models/",
    "gpt": "https://api.openai.com/v1/models/",
    "gemini": "https://generativelanguage.googleapis.com/v1beta/models/",
}
LOGIN_S = 300
# Models that cannot look at a screenshot and answer in text.
NOT_FOR_THIS = re.compile(
    r"embed|tts|audio|realtime|live|image|imagen|veo|whisper|transcri|moderation|dall|sora|instruct|babbage|davinci|"
    r"gpt-3|aqa|gemma|search|robotics|native|lyria",
    re.I,
)


def _headers(name: str, key: str) -> dict[str, str]:
    if name == "claude":
        return {"x-api-key": key, "anthropic-version": "2023-06-01"}
    if name == "gemini":
        return {"x-goog-api-key": key}
    return {"Authorization": f"Bearer {key}"}


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):  # a key never follows a redirect to another host
        return None


def _ask_vendor(name: str, key: str, model: str) -> tuple[dict, str]:
    """Look up one model, or all of them when `model` is empty. Returns the answer and what went wrong."""
    if not key.isascii() or any(c.isspace() for c in key):
        return {}, t("API 키 형식이 올바르지 않습니다.", "This does not look like an API key.")
    more = {"claude": "?limit=1000", "gemini": "?pageSize=1000"}.get(name, "")
    url = MODELS_URL[name] + model if model else MODELS_URL[name].rstrip("/") + more
    request = urllib.request.Request(url, headers=_headers(name, key))
    try:
        with urllib.request.build_opener(_NoRedirect).open(request, timeout=12) as reply:
            return json.load(reply), ""
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return {}, t(f"키는 확인됐지만 '{model}' 모델을 쓸 수 없습니다.", f"The key works, but the model '{model}' cannot be used.")
        if exc.code in (400, 401, 403):
            return {}, t("API 키가 유효하지 않습니다.", "The API key is not valid.")
        if exc.code == 429:
            return {}, t("사용 한도를 넘었습니다. 잠시 후 다시 시도해 주세요.", "The usage limit is reached. Try again later.")
        return {}, t(f"확인하지 못했습니다. (HTTP {exc.code})", f"It could not be checked. (HTTP {exc.code})")
    except (OSError, ValueError):
        return {}, t("인터넷 연결을 확인해 주세요.", "Check the internet connection.")


def check_key(name: str, key: str, model: str) -> str:
    """Returns "" when the vendor accepts this key for this model, else the reason."""
    return _ask_vendor(name, key, model)[1]


def models(name: str, method: str, key: str = "") -> list[dict]:
    """The models to choose from, fetched from the vendor: [{"id", "name"}]. Raises RuntimeError with the reason."""
    if method == "cli":
        if problem := check_cli(name):
            raise RuntimeError(problem)
        found = list_models(name)
    else:
        answer, problem = _ask_vendor(name, key, "")
        if problem:
            raise RuntimeError(problem)
        listed = answer.get("models" if name == "gemini" else "data") or []
        if name == "gemini":
            listed = [
                {"id": m["name"].removeprefix("models/"), "display_name": m.get("displayName")}
                for m in listed
                if "generateContent" in m.get("supportedGenerationMethods", [])
            ]
        elif name == "gpt":
            listed = sorted(listed, key=lambda m: m.get("created", 0), reverse=True)
            listed = [m for m in listed if re.match(r"gpt-|o\d|chatgpt", m["id"])]
        found = [{"id": m["id"], "name": m.get("display_name")} for m in listed if not NOT_FOR_THIS.search(m["id"])]
    return [{"id": m["id"], "name": m["name"] or m["id"]} for m in found if MODEL_NAME.match(m["id"])]


def check_cli(name: str) -> str:
    """Returns "" when the program is installed and signed in, else what is missing."""
    try:
        program = find_program(name)
    except RuntimeError as exc:
        return str(exc)
    if name == "gemini":
        signed_in = (gemini_home() / ".gemini" / "oauth_creds.json").exists()
        return "" if signed_in else t("Google 로그인이 필요합니다.", "Sign in with Google first.")
    args = ["auth", "status"] if name == "claude" else ["login", "status"]
    try:
        done = subprocess.run(
            [program, *args], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=25,
            stdin=subprocess.DEVNULL, cwd=work_dir(), env=child_env(name), creationflags=NO_WINDOW,
        )  # fmt: skip
    except subprocess.TimeoutExpired:
        return t("로그인 상태를 확인하지 못했습니다.", "The sign-in could not be checked.")
    output = done.stdout + done.stderr
    if name == "claude" and '"loggedIn": true' in output:
        return ""
    if name == "gpt" and done.returncode == 0 and "Logged in" in output:
        return ""
    return cli_error("not logged in")


def login(name: str) -> subprocess.Popen | GeminiSignIn:
    """Open the program's own sign-in, which continues in the browser."""
    if sys.platform != "win32":
        raise RuntimeError(t("Windows에서만 로그인할 수 있습니다.", "Signing in works on Windows only."))
    if name == "gemini":
        find_program(name)
        return GeminiSignIn()
    quiet = subprocess.STARTUPINFO(dwFlags=subprocess.STARTF_USESHOWWINDOW, wShowWindow=7)  # minimised, not in front
    return subprocess.Popen(
        [find_program(name), *LOGIN[name]], cwd=work_dir(), env=child_env(name), startupinfo=quiet,
        creationflags=subprocess.CREATE_NEW_CONSOLE,
    )  # fmt: skip


def end(window: subprocess.Popen | GeminiSignIn) -> None:
    if isinstance(window, GeminiSignIn):
        window.close()
    else:
        kill_tree(window)


def wait_for_login(name: str, window: subprocess.Popen | GeminiSignIn) -> str:
    """Wait until the user has signed in in the browser. Returns "" then, else what went wrong."""
    deadline = time.monotonic() + LOGIN_S
    while time.monotonic() < deadline:
        time.sleep(2)
        closed = window.poll() is not None
        if not check_cli(name):
            for _ in range(10):  # let it finish writing
                if window.poll() is not None:
                    return ""
                time.sleep(0.3)
            end(window)
            return ""
        if closed:
            return t("로그인을 마치지 못했습니다. 다시 시도해 주세요.", "The sign-in was not finished. Try again.")
    end(window)
    return t("로그인 시간이 지났습니다. 다시 시도해 주세요.", "The sign-in took too long. Try again.")
