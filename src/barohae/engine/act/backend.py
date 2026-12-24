"""Where planned input goes: to Windows, or only into a list for a preview."""

from __future__ import annotations

from .events import OSEvent


class DryRunBackend:
    """Records events instead of posting them."""

    name = "dry-run"

    def __init__(self) -> None:
        self.posted: list[OSEvent] = []

    def post(self, e: OSEvent) -> None:
        self.posted.append(e)


def make_input_backend(live: bool):
    if not live:
        return DryRunBackend()
    from .windows import WindowsBackend

    return WindowsBackend()
