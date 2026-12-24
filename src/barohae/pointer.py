"""Shows the work: the mouse glides to its target, with a glowing arrow and the current step next to it (Windows).

The arrow is a click-through window of its own that screen capture leaves out, so the model never sees it.
"""

from __future__ import annotations

import ctypes
import functools
import math
import queue
import sys
import threading
import time
from ctypes import wintypes as w

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from .lang import t

GLIDE_MIN_S, GLIDE_MAX_S = 0.09, 0.26
RIPPLE_S = 0.32
LABEL_CHARS = 26
SIZE = (380, 130)
TIP = (56, 48)  # where the arrow points, from the edge the label is not on
START, END = (92, 178, 255), (168, 110, 255)
ARROW = [(0, 0), (0, 25), (6.2, 19.6), (10.2, 28.6), (15, 26.5), (11, 17.8), (19, 17.2)]


def glide_time(distance: float) -> float:
    return 0.0 if distance < 4 else min(GLIDE_MAX_S, GLIDE_MIN_S + distance / 6000)


def glide_point(start: tuple[float, float], end: tuple[float, float], part: float) -> tuple[float, float]:
    """Slow, fast, slow, along a slight curve; `part` 1 is exactly the target."""
    if part >= 1:
        return end
    eased = part * part * (3 - 2 * part)
    dx, dy = end[0] - start[0], end[1] - start[1]
    bend = math.sin(math.pi * eased) * 0.06
    return start[0] + dx * eased - dy * bend, start[1] + dy * eased + dx * bend


def step_text(verb: str, args: dict, name: str = "") -> str:
    """The step in the user's words. Typed text is never repeated here: it may be private."""
    if verb == "open":
        text = args["text"]
        return t("여는 중: ", "Opening: ") + (text.split("//", 1)[-1].split("/", 1)[0] if "//" in text else text)
    if verb == "press":
        return t("키 누르기: ", "Pressing: ") + "+".join(args.get("keys", ()))
    fixed = {
        "click": ("클릭", "Click"), "double": ("더블클릭", "Double-click"), "drag": ("끌기", "Drag"), "scroll": ("스크롤", "Scroll"),
        "type": ("입력 중", "Typing"), "move": ("이동", "Move"), "wait": ("기다리는 중", "Waiting"),
    }.get(verb)  # fmt: skip
    fixed = t(*fixed) if fixed else ""
    return f"{fixed}: {name}" if fixed and name else fixed


@functools.lru_cache(4)
def _font(size: int) -> ImageFont.ImageFont | ImageFont.FreeTypeFont:
    for name in ("malgunbd.ttf", "malgun.ttf", "segoeui.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


@functools.lru_cache(8)
def _glow(size: tuple[int, int], x: float, y: float, k: float) -> Image.Image:
    glow = Image.new("RGBA", size, (*END, 0))
    draw = ImageDraw.Draw(glow)
    for dx, dy, r, color in ((4, 6, 21, START), (15, 15, 19, END), (0, 19, 15, START)):
        draw.ellipse([x + (dx - r) * k, y + (dy - r) * k, x + (dx + r) * k, y + (dy + r) * k], fill=(*color, 150))
    return glow.filter(ImageFilter.GaussianBlur(9 * k))


@functools.lru_cache(40)
def picture(label: str, ripple: float = 1.0, flip: bool = False, scale: float = 1.0) -> Image.Image:
    """Glow, arrow and label. `ripple` 0..1 is a click ring growing; `flip` puts the label on the left."""
    k = scale * 2  # drawn at twice the size, for smooth edges
    width, height = round(SIZE[0] * k), round(SIZE[1] * k)
    x, y = (SIZE[0] - TIP[0] if flip else TIP[0]) * k, TIP[1] * k
    image = _glow((width, height), x, y, k).copy()
    draw = ImageDraw.Draw(image)
    if ripple < 1:
        r = (6 + 24 * ripple) * k
        draw.ellipse([x - r, y - r, x + r, y + r], outline=(*START, round(255 * (1 - ripple))), width=round(3 * k))
    points = [(x + px * k, y + py * k) for px, py in ARROW]
    mask = Image.new("L", (width, height))
    ImageDraw.Draw(mask).polygon(points, fill=255)
    fill = Image.new("RGBA", (width, height), (*START, 255))
    fade = Image.linear_gradient("L").resize((width, round(29 * k)))
    fill.paste(Image.new("RGBA", fade.size, (*END, 255)), (0, round(y)), fade)
    draw.line([*points, points[0], points[1]], fill=(255, 255, 255, 255), width=round(4 * k), joint="curve")
    image.paste(fill, (0, 0), mask)
    if label:
        label = label if len(label) <= LABEL_CHARS else label[: LABEL_CHARS - 1] + "…"
        font = _font(round(12.5 * k))
        long = draw.textlength(label, font=font)
        left = x - 10 * k - long - 24 * k if flip else x + 22 * k
        top = y + 30 * k
        draw.rounded_rectangle([left, top, left + long + 24 * k, top + 27 * k], 13.5 * k, fill=(16, 20, 40, 235),
                               outline=(*START, 170), width=round(k))  # fmt: skip
        draw.text((left + 12 * k, top + 13.5 * k), label, font=font, fill=(240, 244, 255, 255), anchor="lm")
    return image.resize((round(SIZE[0] * scale), round(SIZE[1] * scale)), Image.LANCZOS)


class _Blend(ctypes.Structure):
    _fields_ = [("op", w.BYTE), ("flags", w.BYTE), ("alpha", w.BYTE), ("format", w.BYTE)]


class _Header(ctypes.Structure):
    _fields_ = [
        ("size", w.DWORD), ("width", w.LONG), ("height", w.LONG), ("planes", w.WORD), ("bits", w.WORD),
        ("compression", w.DWORD), ("image", w.DWORD), ("xppm", w.LONG), ("yppm", w.LONG), ("used", w.DWORD),
        ("important", w.DWORD),
    ]  # fmt: skip


def _mouse() -> tuple[float, float]:
    point = w.POINT()
    ctypes.windll.user32.GetCursorPos(ctypes.byref(point))
    return float(point.x), float(point.y)


class Pointer:
    """The arrow's window. It lives in its own thread and is only visible while a task works."""

    def __init__(self) -> None:
        self.inbox: queue.Queue = queue.Queue()
        self.at: tuple[float, float] | None = None  # where the arrow is; the user's own mouse is elsewhere
        if sys.platform == "win32":
            threading.Thread(target=self._run, daemon=True, name="pointer").start()

    def step(self, label: str) -> None:
        self.inbox.put(("step", label))

    def glide(self, end: tuple[float, float]) -> float:
        """Move the arrow there. Returns how long that takes."""
        start = self.at or _mouse()
        self.at = end
        length = glide_time(math.dist(start, end))
        self.inbox.put(("glide", (start, end, length)))
        return length

    def click(self) -> None:
        self.inbox.put(("click", ""))

    def hide(self) -> None:
        self.inbox.put(("hide", ""))

    def _run(self) -> None:
        try:
            window = _Window()
        except OSError as exc:
            print(f"the work pointer is off: {exc}", flush=True)
            return
        label, visible, clicked, drawn = "", False, -1.0, None
        path, began = None, 0.0
        while True:
            try:
                kind, text = self.inbox.get(timeout=0.016 if visible else None)
                while True:
                    if kind == "step":
                        label, visible = text, True
                    elif kind == "glide":
                        path, began = text, time.monotonic()
                    elif kind == "click":
                        clicked = time.monotonic()
                    else:
                        visible, drawn = False, None
                        window.hide()
                    kind, text = self.inbox.get_nowait()
            except queue.Empty:
                pass
            window.pump()
            if not visible:
                continue
            if path is None:
                path = (_mouse(), _mouse(), 0.0)
            start, end, length = path
            done = 1.0 if length <= 0 else min(1.0, (time.monotonic() - began) / length)
            x, y, flip = window.place(glide_point(start, end, done))
            ripple = min(1.0, (time.monotonic() - clicked) / RIPPLE_S)
            look = (label, round(ripple * 8), flip)
            if look != drawn:
                window.draw(picture(label, look[1] / 8, flip, window.scale))
                drawn = look
            window.show(x, y, 226 + round(29 * math.sin(time.monotonic() * 4)))


class _Window:
    def __init__(self) -> None:
        self.user, self.gdi = ctypes.WinDLL("user32", use_last_error=True), ctypes.WinDLL("gdi32", use_last_error=True)
        u, g = self.user, self.gdi
        u.CreateWindowExW.restype = u.GetDC.restype = u.MonitorFromPoint.restype = w.HANDLE
        u.CreateWindowExW.argtypes = [
            w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD, *[ctypes.c_int] * 4, w.HWND, w.HMENU, w.HINSTANCE, w.LPVOID,
        ]  # fmt: skip
        u.GetDC.argtypes, u.ReleaseDC.argtypes = [w.HWND], [w.HWND, w.HDC]
        u.ShowWindow.argtypes = [w.HWND, ctypes.c_int]
        u.SetWindowDisplayAffinity.argtypes = [w.HWND, w.DWORD]
        u.MonitorFromPoint.argtypes, u.GetMonitorInfoW.argtypes = [w.POINT, w.DWORD], [w.HANDLE, w.LPVOID]
        u.UpdateLayeredWindow.argtypes = [
            w.HWND, w.HDC, w.LPVOID, w.LPVOID, w.HDC, w.LPVOID, w.DWORD, w.LPVOID, w.DWORD,
        ]  # fmt: skip
        g.CreateCompatibleDC.restype = g.CreateDIBSection.restype = g.SelectObject.restype = w.HANDLE
        g.CreateCompatibleDC.argtypes = [w.HDC]
        g.CreateDIBSection.argtypes = [w.HDC, w.LPVOID, w.UINT, w.LPVOID, w.HANDLE, w.DWORD]
        g.SelectObject.argtypes = [w.HDC, w.HANDLE]
        # layered, click-through, always on top, never active, not in the taskbar
        self.hwnd = u.CreateWindowExW(0x080800A8, "Static", "", 0x80000000, 0, 0, 1, 1, None, None, None, None)
        if not self.hwnd:
            raise OSError("no window")
        # The engine's plain BitBlt leaves layered windows out; where Windows allows it, other captures do too.
        u.SetWindowDisplayAffinity(self.hwnd, 0x11)
        self.scale = (u.GetDpiForSystem() or 96) / 96
        self.size = w.SIZE(round(SIZE[0] * self.scale), round(SIZE[1] * self.scale))
        header = _Header(ctypes.sizeof(_Header), self.size.cx, -self.size.cy, 1, 32)
        screen = u.GetDC(None)
        self.bits = ctypes.c_void_p()
        self.dc = g.CreateCompatibleDC(screen)
        g.SelectObject(self.dc, g.CreateDIBSection(screen, ctypes.byref(header), 0, ctypes.byref(self.bits), None, 0))
        u.ReleaseDC(None, screen)
        self.visible = False

    def place(self, tip_at: tuple[float, float]) -> tuple[int, int, bool]:
        """Top left of the window for the arrow's position, and whether the label goes to its left."""
        point = w.POINT(round(tip_at[0]), round(tip_at[1]))
        info = (w.DWORD * 10)(40)
        self.user.GetMonitorInfoW(self.user.MonitorFromPoint(point, 2), info)
        right = ctypes.c_long(info[3]).value
        flip = point.x + (SIZE[0] - TIP[0]) * self.scale > right
        tip = SIZE[0] - TIP[0] if flip else TIP[0]
        return round(point.x - tip * self.scale), round(point.y - TIP[1] * self.scale), flip

    def draw(self, image: Image.Image) -> None:
        r, g, b, a = image.split()
        premultiplied = Image.composite(image, Image.new("RGBA", image.size), a)
        r, g, b, _ = premultiplied.split()
        data = Image.merge("RGBA", (b, g, r, a)).tobytes()
        ctypes.memmove(self.bits, data, len(data))

    def show(self, x: int, y: int, alpha: int) -> None:
        blend = _Blend(0, 0, ctypes.c_byte(alpha).value, 1)
        self.user.UpdateLayeredWindow(
            self.hwnd, None, ctypes.byref(w.POINT(x, y)), ctypes.byref(self.size), self.dc, ctypes.byref(w.POINT(0, 0)),
            0, ctypes.byref(blend), 2,
        )  # fmt: skip
        if not self.visible:
            self.visible = True
            self.user.ShowWindow(self.hwnd, 4)

    def hide(self) -> None:
        self.visible = False
        self.user.ShowWindow(self.hwnd, 0)

    def pump(self) -> None:
        message = w.MSG()
        while self.user.PeekMessageW(ctypes.byref(message), None, 0, 0, 1):
            self.user.DispatchMessageW(ctypes.byref(message))
