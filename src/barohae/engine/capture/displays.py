"""Displays and pointer position."""

from __future__ import annotations

from ..types import DisplayGeometry


def list_displays() -> list[DisplayGeometry]:
    from .displays_win import list_displays as windows_displays

    return windows_displays()


def cursor_position() -> tuple[float, float]:
    from .displays_win import cursor_position as windows_cursor

    return windows_cursor()


def display_at(x: float, y: float, displays: list[DisplayGeometry] | None = None) -> DisplayGeometry | None:
    for d in displays or list_displays():
        if d.x <= x < d.x + d.width_pt and d.y <= y < d.y + d.height_pt:
            return d
    return None


def pick_display(index: int = 0) -> DisplayGeometry:
    """0: the display under the pointer; 1..N: main first, then left to right."""
    displays = list_displays()
    if not displays:
        raise RuntimeError("no active display: the screen is asleep or locked")
    if index > 0:
        return displays[min(index, len(displays)) - 1]
    x, y = cursor_position()
    return display_at(x, y, displays) or displays[0]
