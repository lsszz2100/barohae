"""Screen capture on Windows. GDI scales while it copies, which is twice as fast as scaling afterwards."""

from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes

from PIL import Image

from ..types import DisplayGeometry
from .gate import fit_size

SRCCOPY = 0x00CC0020
HALFTONE = 4


class CaptureError(RuntimeError):
    pass


class _BitmapInfo(ctypes.Structure):
    _fields_ = [
        ("size", wintypes.DWORD), ("width", wintypes.LONG), ("height", wintypes.LONG), ("planes", wintypes.WORD),
        ("bits", wintypes.WORD), ("compression", wintypes.DWORD), ("image_size", wintypes.DWORD),
        ("x_ppm", wintypes.LONG), ("y_ppm", wintypes.LONG), ("used", wintypes.DWORD), ("important", wintypes.DWORD),
    ]  # fmt: skip


class GdiBackend:
    name = "gdi"

    def __init__(self) -> None:
        self.user32 = ctypes.WinDLL("user32", use_last_error=True)
        self.gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
        handle, integer, number = wintypes.HANDLE, ctypes.c_int, wintypes.DWORD
        for library, name, result, args in (
            (self.user32, "GetDC", handle, [wintypes.HWND]),
            (self.user32, "ReleaseDC", integer, [wintypes.HWND, handle]),
            (self.gdi32, "CreateCompatibleDC", handle, [handle]),
            (self.gdi32, "CreateCompatibleBitmap", handle, [handle, integer, integer]),
            (self.gdi32, "SelectObject", handle, [handle, handle]),
            (self.gdi32, "SetStretchBltMode", integer, [handle, integer]),
            (self.gdi32, "SetBrushOrgEx", integer, [handle, integer, integer, ctypes.c_void_p]),
            (self.gdi32, "StretchBlt", integer, [handle, *[integer] * 4, handle, *[integer] * 4, number]),
            (self.gdi32, "GetDIBits", integer, [handle, handle, number, number, ctypes.c_void_p, ctypes.c_void_p, number]),
            (self.gdi32, "DeleteObject", integer, [handle]),
            (self.gdi32, "DeleteDC", integer, [handle]),
        ):  # fmt: skip
            function = getattr(library, name)
            function.restype, function.argtypes = result, args

    def grab(self, display: DisplayGeometry, max_edge: int) -> Image.Image:
        source = tuple(int(v) for v in (display.x, display.y, display.width_pt, display.height_pt))
        width, height = fit_size(source[2], source[3], max_edge)
        gdi = self.gdi32
        screen = self.user32.GetDC(None)
        memory = gdi.CreateCompatibleDC(screen)
        bitmap = gdi.CreateCompatibleBitmap(screen, width, height)
        try:
            before = gdi.SelectObject(memory, bitmap)
            gdi.SetStretchBltMode(memory, HALFTONE)
            gdi.SetBrushOrgEx(memory, 0, 0, None)
            copied = gdi.StretchBlt(memory, 0, 0, width, height, screen, *source, SRCCOPY)
            gdi.SelectObject(memory, before)
            info = _BitmapInfo(ctypes.sizeof(_BitmapInfo), width, -height, 1, 32)
            pixels = ctypes.create_string_buffer(width * height * 4)
            if not copied or not gdi.GetDIBits(memory, bitmap, 0, height, pixels, ctypes.byref(info), 0):
                raise CaptureError(f"screen capture failed (Windows error {ctypes.get_last_error()})")
            return Image.frombuffer("RGB", (width, height), pixels, "raw", "BGRX", 0, 1).copy()
        finally:
            gdi.DeleteObject(bitmap)
            gdi.DeleteDC(memory)
            self.user32.ReleaseDC(None, screen)


def make_backend() -> GdiBackend:
    if sys.platform != "win32":
        raise CaptureError("screen capture needs Windows")
    return GdiBackend()
