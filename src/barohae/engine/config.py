"""What one run needs to know. API keys are read from the environment when used and never stored here."""

from __future__ import annotations

import ipaddress
import os
from dataclasses import dataclass, field
from urllib.parse import urlsplit

DEFAULT_KEY_ENVS: dict[str, list[str]] = {
    "openai": ["OPENAI_API_KEY"],
    "anthropic": ["ANTHROPIC_API_KEY"],
    "gemini": ["GEMINI_API_KEY"],
    "openai-compatible": ["OPENAI_COMPATIBLE_API_KEY"],
}
DEFAULT_BASE_URLS: dict[str, str] = {
    "openai": "https://api.openai.com/v1",
    "anthropic": "https://api.anthropic.com/v1",
    "gemini": "https://generativelanguage.googleapis.com/v1beta",
}


class ConfigError(ValueError):
    """A setting that cannot work."""


def _is_loopback(host: str | None) -> bool:
    if not host:
        return False
    name = host.strip("[]").lower().rstrip(".")
    if name == "localhost":
        return True
    try:
        ip = ipaddress.ip_address(name)
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return ip.is_loopback


def check_base_url(vendor: str, url: str) -> None:
    """Keys and screenshots go to this address: https only, except on this computer."""
    parts = urlsplit(url)
    if "@" in parts.netloc or not parts.hostname:
        raise ConfigError(f"the address for {vendor!r} is not valid")
    if parts.scheme != "https" and not (parts.scheme == "http" and _is_loopback(parts.hostname)):
        raise ConfigError(f"the address for {vendor!r} must use https")


@dataclass
class Config:
    provider: str = ""
    max_edge: int = 1280
    fps: float = 4.0
    jpeg_quality: int = 70
    change_threshold: float = 1.5
    heartbeat_s: float = 2.0
    ring_size: int = 8
    display: int = 0  # 0: the display under the pointer
    max_seconds: float = 120.0
    max_tokens: int = 600
    risk_threshold: float = 0.6
    risk_timeout_s: float = 2.5
    risk_check: str = "mutating"
    risk_fast_path: bool = True
    reasoning_effort: str = ""
    key_envs: dict[str, list[str]] = field(default_factory=lambda: {k: list(v) for k, v in DEFAULT_KEY_ENVS.items()})
    base_urls: dict[str, str] = field(default_factory=lambda: dict(DEFAULT_BASE_URLS))

    def api_key(self, vendor: str) -> str | None:
        return next((os.environ[n] for n in self.key_envs.get(vendor, []) if os.environ.get(n)), None)

    def base_url(self, vendor: str) -> str:
        url = self.base_urls.get(vendor, "")
        if url:
            check_base_url(vendor, url)
        return url

    def ollama_think(self, model: str) -> bool:
        return True


def split_spec(spec: str) -> tuple[str, str]:
    """"anthropic:claude-haiku-5-5" -> ("anthropic", "claude-haiku-5-5")."""
    vendor, _, model = spec.partition(":")
    return vendor.strip().lower(), model.strip()
