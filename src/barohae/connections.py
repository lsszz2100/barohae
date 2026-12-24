"""Signing in to the AIs and checking that a sign-in or an API key really works."""

from __future__ import annotations

import json
import subprocess
import sys
import urllib.error
import urllib.request

from .cli_ai import NO_WINDOW, child_env, cli_error, find_program, gemini_home
from .paths import work_dir

LOGIN = {"claude": ["auth", "login"], "gpt": ["login"], "gemini": ["--skip-trust"]}
MODELS_URL = {
    "claude": "https://api.anthropic.com/v1/models/",
    "gpt": "https://api.openai.com/v1/models/",
    "gemini": "https://generativelanguage.googleapis.com/v1beta/models/",
}


def _headers(name: str, key: str) -> dict[str, str]:
    if name == "claude":
        return {"x-api-key": key, "anthropic-version": "2023-06-01"}
    if name == "gemini":
        return {"x-goog-api-key": key}
    return {"Authorization": f"Bearer {key}"}


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):  # a key never follows a redirect to another host
        return None


def check_key(name: str, key: str, model: str) -> str:
    """Ask the vendor about the model with this key. Returns "" when both are good, else the reason."""
    if not key.isascii() or any(c.isspace() for c in key):
        return "API 키 형식이 올바르지 않습니다."
    request = urllib.request.Request(MODELS_URL[name] + model, headers=_headers(name, key))
    try:
        with urllib.request.build_opener(_NoRedirect).open(request, timeout=12) as reply:
            json.load(reply)
        return ""
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return f"키는 확인됐지만 '{model}' 모델을 쓸 수 없습니다."
        if exc.code in (400, 401, 403):
            return "API 키가 유효하지 않습니다."
        if exc.code == 429:
            return "사용 한도를 넘었습니다. 잠시 후 다시 시도해 주세요."
        return f"확인하지 못했습니다. (HTTP {exc.code})"
    except (OSError, ValueError):
        return "인터넷 연결을 확인해 주세요."


def check_cli(name: str) -> str:
    """Returns "" when the program is installed and signed in, else what is missing."""
    try:
        program = find_program(name)
    except RuntimeError as exc:
        return str(exc)
    if name == "gemini":
        signed_in = (gemini_home() / ".gemini" / "oauth_creds.json").exists()
        return "" if signed_in else "Google 로그인이 필요합니다."
    args = ["auth", "status"] if name == "claude" else ["login", "status"]
    try:
        done = subprocess.run(
            [program, *args], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=25,
            stdin=subprocess.DEVNULL, cwd=work_dir(), env=child_env(name), creationflags=NO_WINDOW,
        )  # fmt: skip
    except subprocess.TimeoutExpired:
        return "로그인 상태를 확인하지 못했습니다."
    output = done.stdout + done.stderr
    if name == "claude" and '"loggedIn": true' in output:
        return ""
    if name == "gpt" and done.returncode == 0 and "Logged in" in output:
        return ""
    return cli_error("not logged in")


def login(name: str) -> None:
    """Open the program's own sign-in, which continues in the browser."""
    if sys.platform != "win32":
        raise RuntimeError("Windows에서만 로그인할 수 있습니다.")
    subprocess.Popen(
        [find_program(name), *LOGIN[name]], cwd=work_dir(), env=child_env(name),
        creationflags=subprocess.CREATE_NEW_CONSOLE,
    )  # fmt: skip
