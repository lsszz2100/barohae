"""Provider registry: "vendor:model" -> Provider instance (lazy imports)."""

from __future__ import annotations

import importlib
import inspect
from typing import Any

from ..config import Config, ConfigError, split_spec
from .base import Frame, Message, Provider, ProviderError, StreamTiming, ToolSpec

__all__ = ["get_provider", "VENDORS", "Provider", "Message", "Frame", "ToolSpec", "StreamTiming", "ProviderError"]

VENDORS: dict[str, str] = {
    "openai": "openai_responses",
    "anthropic": "anthropic",
    "gemini": "gemini",
    "openai-compatible": "openai_compatible",
    "fake": "fake",
}


def instantiate(module: Any, suffix: str, rest: str, config: Config, **extra: Any) -> Any:
    """Call module.create(rest, config) or fall back to a `*<suffix>` class."""
    create = getattr(module, "create", None)
    if callable(create):
        return create(rest, config, **extra) if extra else create(rest, config)
    for _, cls in inspect.getmembers(module, inspect.isclass):
        if cls.__module__ == module.__name__ and cls.__name__.endswith(suffix):
            params = inspect.signature(cls).parameters
            kwargs: dict[str, Any] = {}
            if "model" in params:
                kwargs["model"] = rest
            if "config" in params:
                kwargs["config"] = config
            kwargs.update({k: v for k, v in extra.items() if k in params})
            return cls(**kwargs)
    raise ValueError(f"{module.__name__} has no create() or *{suffix} class")


def spec_problem(spec: str) -> str | None:
    """Why a provider spec can never make a provider (an unknown vendor, a vendor without a model), or None."""
    vendor, model = split_spec(spec)
    if VENDORS.get(vendor) is None:
        return f"unknown provider vendor {vendor!r}; known: {', '.join(sorted(VENDORS))}"
    if not model and vendor != "fake":
        return f"provider spec {spec!r} needs a model, e.g. {vendor}:<model>"
    return None


def get_provider(spec: str, config: Config | None = None) -> Provider:
    config = config or Config()
    if why := spec_problem(spec):
        raise ConfigError(why)
    vendor, model = split_spec(spec)
    mod_name = VENDORS[vendor]
    try:
        module = importlib.import_module(f"{__name__}.{mod_name}")
    except ModuleNotFoundError as exc:
        raise ConfigError(f"provider {vendor!r} is not available in this build ({exc.name})") from exc
    extra = {"vendor": vendor} if mod_name == "openai_compatible" else {}
    return instantiate(module, "Provider", model, config, **extra)
