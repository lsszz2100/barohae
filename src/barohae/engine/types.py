"""Shared value types used across providers, deciders, capture and the brain."""

from __future__ import annotations

import base64
from dataclasses import dataclass, field
from typing import Any, Literal


@dataclass
class Message:
    """One chat message."""

    role: Literal["system", "user", "assistant"]
    content: str


@dataclass
class DisplayGeometry:
    """Where a captured display sits in global screen space."""

    display_id: int
    x: float
    y: float
    width_pt: float
    height_pt: float
    scale: float = 2.0
    is_main: bool = True


@dataclass
class Frame:
    """One captured, downscaled, JPEG-encoded screen frame."""

    jpeg: bytes
    width: int
    height: int
    t: float
    seq: int = 0
    display: DisplayGeometry | None = None
    changed: bool = True
    diff: float = 0.0
    label: str = ""
    meta: dict[str, Any] = field(default_factory=dict)

    @property
    def mime(self) -> str:
        return "image/jpeg"

    def b64(self) -> str:
        return base64.b64encode(self.jpeg).decode("ascii")

    def data_url(self) -> str:
        return f"data:image/jpeg;base64,{self.b64()}"


@dataclass
class ToolSpec:
    """Optional function/tool description."""

    name: str
    description: str
    parameters: dict[str, Any] = field(default_factory=dict)
