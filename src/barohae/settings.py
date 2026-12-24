"""User settings, and API keys encrypted for this Windows account (DPAPI)."""

from __future__ import annotations

import base64
import ctypes
import json
import os
import re
import sys
import threading
from pathlib import Path

from . import lang
from .paths import data_dir

AIS = ("claude", "gpt", "gemini")
METHODS = ("cli", "api")
API_VENDOR = {"claude": "anthropic", "gpt": "openai", "gemini": "gemini"}
KEY_ENV = {"claude": "ANTHROPIC_API_KEY", "gpt": "OPENAI_API_KEY", "gemini": "GEMINI_API_KEY"}
DEFAULT_MODEL = {
    ("claude", "cli"): "claude-sonnet-5-6",
    ("claude", "api"): "claude-haiku-5-5",
    ("gpt", "cli"): "gpt-6.1-terra",
    ("gpt", "api"): "gpt-6-luna",
    ("gemini", "cli"): "",
    ("gemini", "api"): "gemini-3.1-flash-lite",
}
MODEL_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$")


def _dpapi(data: bytes, protect: bool) -> bytes:
    if sys.platform != "win32":
        raise RuntimeError("API keys can only be stored on Windows")
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_char))]

    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    buffer = ctypes.create_string_buffer(data, len(data))
    source, out = Blob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char))), Blob()
    call = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    if not call(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(out)):
        raise OSError(ctypes.get_last_error(), "DPAPI failed")
    try:
        return ctypes.string_at(out.data, out.size)
    finally:
        kernel32.LocalFree(ctypes.cast(out.data, ctypes.c_void_p))


def protect(text: str) -> str:
    return base64.b64encode(_dpapi(text.encode(), True)).decode()


def unprotect(text: str) -> str:
    return _dpapi(base64.b64decode(text), False).decode()


class Settings:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or data_dir() / "settings.json"
        self.lock = threading.RLock()
        self.active = "claude"
        self.confirm = False
        self.pinned = False
        self.language = lang.of_windows()
        self.place: list[int] | None = None  # where the pinned widget belongs
        self.ai = {name: {"method": "cli", "models": {}} for name in AIS}
        self.keys: dict[str, str] = {}
        self._load()
        lang.use(self.language)

    def _load(self) -> None:
        try:
            saved = json.loads(self.path.read_text(encoding="utf-8"))
            self.active = saved["active"] if saved.get("active") in AIS else "claude"
            self.confirm = saved.get("confirm") is True
            self.pinned = saved.get("pinned") is True
            if saved.get("language") in lang.LANGUAGES:
                self.language = saved["language"]
            place = saved.get("place")
            if isinstance(place, list) and len(place) == 2 and all(type(v) is int for v in place):
                self.place = place
            for name in AIS:
                entry = saved.get("ai", {}).get(name, {})
                if entry.get("method") in METHODS:
                    self.ai[name]["method"] = entry["method"]
                self.ai[name]["models"] = {
                    m: v for m, v in entry.get("models", {}).items() if m in METHODS and MODEL_NAME.match(v)
                }
            self.keys = {n: k for n, k in saved.get("keys", {}).items() if n in AIS}
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            pass

    def save(self) -> None:
        with self.lock:
            data = {
                "active": self.active, "confirm": self.confirm, "pinned": self.pinned, "place": self.place,
                "language": self.language, "ai": self.ai, "keys": self.keys,
            }  # fmt: skip
            temp = self.path.with_suffix(".tmp")
            temp.write_text(json.dumps(data, indent=1), encoding="utf-8")
            os.replace(temp, self.path)

    def method(self, name: str) -> str:
        return self.ai[name]["method"]

    def model(self, name: str, method: str | None = None) -> str:
        method = method or self.method(name)
        return self.ai[name]["models"].get(method) or DEFAULT_MODEL[name, method]

    def key(self, name: str) -> str:
        try:
            return unprotect(self.keys[name]) if name in self.keys else ""
        except (OSError, ValueError, RuntimeError):
            return ""

    def update(self, name: str, method: str, model: str = "", key: str = "") -> None:
        with self.lock:
            self.ai[name]["method"] = method
            if model and model != DEFAULT_MODEL[name, method]:
                self.ai[name]["models"][method] = model
            else:
                self.ai[name]["models"].pop(method, None)
            if key:
                self.keys[name] = protect(key)
            self.save()

    def forget_key(self, name: str) -> None:
        with self.lock:
            self.keys.pop(name, None)
            self.ai[name]["method"] = "cli"
            self.save()

    def public(self) -> dict:
        """For the settings page. It says whether a key is saved, never the key."""
        return {
            "active": self.active,
            "confirm": self.confirm,
            "language": self.language,
            "ai": {
                name: {
                    "method": self.method(name),
                    "models": {m: self.model(name, m) for m in METHODS},
                    "chosen": {m: self.ai[name]["models"].get(m, "") for m in METHODS},
                    "standard": {m: DEFAULT_MODEL[name, m] for m in METHODS},
                    "has_key": name in self.keys,
                }
                for name in AIS
            },
        }
