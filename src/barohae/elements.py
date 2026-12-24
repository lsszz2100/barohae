"""Names and exact positions of the buttons, links and fields in the window in front (Windows UI Automation)."""

from __future__ import annotations

import asyncio
import re
import time
from concurrent.futures import ThreadPoolExecutor

KINDS = {
    50000: "button", 50002: "checkbox", 50003: "combobox", 50004: "field", 50005: "link", 50007: "item",
    50011: "menuitem", 50013: "radio", 50019: "tab", 50031: "button", 50024: "item",
}  # fmt: skip
ITEMS = "Clickable items (name, centre x y): "
BUDGET_S = 0.4
SLOW_S = 1.0
PAUSE_S = 60
LIMIT = 90


def lines(found: list[tuple[int, str, tuple[int, int, int, int]]], display, frame, grid: bool = False) -> list[str]:
    """Screen rectangles -> `kind "name" x y` lines in the coordinates the model writes."""
    out: list[str] = []
    seen = set()
    width, height = (1000, 1000) if grid else (frame.width, frame.height)
    for kind, name, (left, top, right, bottom) in found:
        name = re.sub(r"\s+", " ", name.replace('"', "'")).strip()[:40]
        if not name or right - left < 4 or bottom - top < 4:
            continue
        x = round(((left + right) / 2 - display.x) * width / display.width_pt)
        y = round(((top + bottom) / 2 - display.y) * height / display.height_pt)
        line = f'{KINDS[kind]} "{name}" {x} {y}'
        if 0 <= x < width and 0 <= y < height and line not in seen:
            seen.add(line)
            out.append(line)
    return out[:LIMIT]


class ScreenReader:
    """Reads in its own thread: some apps answer slowly, and the model must not wait for them."""

    def __init__(self) -> None:
        self.thread = ThreadPoolExecutor(1, thread_name_prefix="elements")
        self.busy = None
        self.last: tuple[float, int, list] = (0.0, 0, [])
        self.slow: dict[int, float] = {}
        self.api = None
        self.thread.submit(self._open)

    def _open(self) -> None:
        try:
            import comtypes.client

            comtypes.client.GetModule("UIAutomationCore.dll")
            from comtypes.gen import UIAutomationClient as uia

            api = comtypes.client.CreateObject(uia.CUIAutomation8, interface=uia.IUIAutomation2)
            api.ConnectionTimeout, api.TransactionTimeout = 400, 600
            wanted = None
            for kind in KINDS:
                one = api.CreatePropertyCondition(uia.UIA_ControlTypePropertyId, kind)
                wanted = one if wanted is None else api.CreateOrCondition(wanted, one)
            for prop, value in ((uia.UIA_IsOffscreenPropertyId, False), (uia.UIA_IsEnabledPropertyId, True)):
                wanted = api.CreateAndCondition(wanted, api.CreatePropertyCondition(prop, value))
            cache = api.CreateCacheRequest()
            for prop in (uia.UIA_NamePropertyId, uia.UIA_ControlTypePropertyId, uia.UIA_BoundingRectanglePropertyId):
                cache.AddProperty(prop)
            cache.AutomationElementMode = uia.AutomationElementMode_None
            self.scope = uia.TreeScope_Descendants
            self.wanted, self.cache, self.api = wanted, cache, api
        except Exception as exc:
            print(f"screen elements are off: {exc}", flush=True)

    def _read(self, hwnd: int) -> list[tuple[int, str, tuple[int, int, int, int]]]:
        if self.api is None:
            return []
        start = time.monotonic()
        found = []
        try:
            items = self.api.ElementFromHandle(hwnd).FindAllBuildCache(self.scope, self.wanted, self.cache)
            for i in range(min(items.Length, 400)):
                item = items.GetElement(i)
                box = item.CachedBoundingRectangle
                found.append((item.CachedControlType, item.CachedName or "", (box.left, box.top, box.right, box.bottom)))
        except Exception:  # apps fail here in many ways (COMError is no OSError); the screenshot is enough to go on
            found = []
        if time.monotonic() - start > SLOW_S:
            self.slow[hwnd] = time.monotonic()
        self.last = (time.monotonic(), hwnd, found)
        return found

    def glance(self, hwnd: int | None) -> None:
        """Read ahead, for a request that is being spoken."""
        if hwnd and not (self.busy and not self.busy.done()) and time.monotonic() - self.slow.get(hwnd, -PAUSE_S) >= PAUSE_S:
            self.busy = self.thread.submit(self._read, hwnd)

    async def read(self, hwnd: int | None, recent_s: float = 0) -> list[tuple[int, str, tuple[int, int, int, int]]]:
        if hwnd and self.busy and not self.busy.done() and recent_s:
            await asyncio.wait([asyncio.wrap_future(self.busy)], timeout=BUDGET_S)
        when, window, found = self.last
        if hwnd and window == hwnd and time.monotonic() - when < recent_s:
            return found
        if not hwnd or (self.busy and not self.busy.done()):
            return []
        if time.monotonic() - self.slow.get(hwnd, -PAUSE_S) < PAUSE_S:
            return []
        self.busy = self.thread.submit(self._read, hwnd)
        try:
            return await asyncio.wait_for(asyncio.shield(asyncio.wrap_future(self.busy)), BUDGET_S)
        except asyncio.TimeoutError:
            return []
