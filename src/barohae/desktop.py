"""The widget window, the window the user was working in, and quick keys for it (Windows).

Clicking the widget gives it the keyboard. `Desktop` remembers the window that was in front before, so a task's
keys go there and its screenshot shows the right monitor.
"""

from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import threading
import time

from .lang import t

WIDGET_TITLE = "Barohae"
SIZES = {"panel": (320, 138), "settings": (320, 392)}  # at 100 % scaling
MARGIN = 10
TALLEST = 0.75  # of the screen
GROW, SHRINK = 150, 700  # pixels a second: a line of text about every 0.12 s
PAINT_S = 0.09  # for the browser to draw the taller page
CORNER = 36
WINDOWS = sys.platform == "win32"

HWND_TOPMOST = -1
SWP_NOSIZE, SWP_NOMOVE, SWP_NOACTIVATE, SWP_SHOWWINDOW = 0x1, 0x2, 0x10, 0x40
SWP_NOZORDER = 0x0004
WM_CLOSE, SW_MINIMIZE, SW_RESTORE, VK_LBUTTON = 0x10, 6, 9, 0x01
_SHELL = {"Shell_TrayWnd", "Shell_SecondaryTrayWnd", "Progman", "WorkerW", "XamlExplorerHostIslandWindow"}

if WINDOWS:
    import winreg
    from ctypes import wintypes as w

    _u = ctypes.WinDLL("user32", use_last_error=True)
    _k = ctypes.WinDLL("kernel32", use_last_error=True)
    _g = ctypes.WinDLL("gdi32", use_last_error=True)
    _d = ctypes.WinDLL("dwmapi")
    _ENUM = ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
    _MON = ctypes.WINFUNCTYPE(w.BOOL, w.HMONITOR, w.HDC, ctypes.POINTER(w.RECT), w.LPARAM)

    class _MonitorInfo(ctypes.Structure):
        _fields_ = [("cbSize", w.DWORD), ("rcMonitor", w.RECT), ("rcWork", w.RECT), ("dwFlags", w.DWORD)]

    _u.GetForegroundWindow.restype = w.HWND
    _u.WindowFromPoint.restype = _u.GetAncestor.restype = w.HWND
    _u.WindowFromPoint.argtypes, _u.GetAncestor.argtypes = [w.POINT], [w.HWND, w.UINT]
    for _name, _args in {
        "EnumWindows": [_ENUM, w.LPARAM],
        "IsWindow": [w.HWND],
        "IsWindowVisible": [w.HWND],
        "IsIconic": [w.HWND],
        "ShowWindow": [w.HWND, ctypes.c_int],
        "SetForegroundWindow": [w.HWND],
        "BringWindowToTop": [w.HWND],
        "GetWindowTextW": [w.HWND, w.LPWSTR, ctypes.c_int],
        "GetClassNameW": [w.HWND, w.LPWSTR, ctypes.c_int],
        "GetWindowThreadProcessId": [w.HWND, ctypes.POINTER(w.DWORD)],
        "AttachThreadInput": [w.DWORD, w.DWORD, w.BOOL],
        "SetWindowPos": [w.HWND, w.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, w.UINT],
        "MonitorFromWindow": [w.HWND, w.DWORD],
        "GetMonitorInfoW": [w.HMONITOR, ctypes.POINTER(_MonitorInfo)],
        "EnumDisplayMonitors": [w.HDC, ctypes.POINTER(w.RECT), _MON, w.LPARAM],
        "GetDpiForWindow": [w.HWND],
        "GetCursorPos": [ctypes.POINTER(w.POINT)],
        "GetWindowRect": [w.HWND, ctypes.POINTER(w.RECT)],
        "EnumChildWindows": [w.HWND, _ENUM, w.LPARAM],
        "SetWindowRgn": [w.HWND, w.HANDLE, w.BOOL],
        "PostMessageW": [w.HWND, w.UINT, w.WPARAM, w.LPARAM],
        "GetAsyncKeyState": [ctypes.c_int],
    }.items():
        getattr(_u, _name).argtypes = _args
    _u.MonitorFromWindow.restype = w.HMONITOR
    _u.GetAsyncKeyState.restype = ctypes.c_short
    _g.CreateRoundRectRgn.restype = w.HANDLE
    _k.OpenProcess.argtypes = [w.DWORD, w.BOOL, w.DWORD]
    _k.OpenProcess.restype = w.HANDLE
    _k.CloseHandle.argtypes = [w.HANDLE]
    _k.QueryFullProcessImageNameW.argtypes = [w.HANDLE, w.DWORD, w.LPWSTR, ctypes.POINTER(w.DWORD)]


def _text(fn, hwnd) -> str:
    buf = ctypes.create_unicode_buffer(256)
    fn(hwnd, buf, 256)
    return buf.value


def _exe(hwnd) -> str:
    pid = w.DWORD()
    _u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    handle = _k.OpenProcess(0x1000, False, pid.value)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return ""
    try:
        buf, size = ctypes.create_unicode_buffer(1024), w.DWORD(1024)
        _k.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size))
        return os.path.basename(buf.value).lower()
    finally:
        _k.CloseHandle(handle)


def _rect(hwnd):
    rect = w.RECT()
    _u.GetWindowRect(hwnd, ctypes.byref(rect))
    return rect


def _page(hwnd):
    """The web page inside the widget's window: the window without its title bar and borders."""
    found = []

    def look(child, _):
        if _text(_u.GetClassNameW, child) == "Chrome_RenderWidgetHostHWND":
            found.append(child)
        return not found

    _u.EnumChildWindows(hwnd, _ENUM(look), 0)
    return _rect(found[0] if found else hwnd)


def _windows() -> list:
    """Visible top-level windows, front to back."""
    found = []

    def add(hwnd, _):
        if _u.IsWindowVisible(hwnd):
            found.append(hwnd)
        return True

    _u.EnumWindows(_ENUM(add), 0)
    return found


def _monitor(handle) -> _MonitorInfo:
    info = _MonitorInfo(cbSize=ctypes.sizeof(_MonitorInfo))
    _u.GetMonitorInfoW(handle, ctypes.byref(info))
    return info


def app_path(exe: str) -> str | None:
    """Full path of an installed app, from the App Paths registry key."""
    for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            path = winreg.QueryValue(root, rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{exe}").strip('"')
        except OSError:
            continue
        if path:  # the per-user key can exist with no path
            return path
    return None


class Desktop:
    def __init__(self) -> None:
        self.target = None  # the last window in front that is not the widget
        self.widget = None
        self.pinned = False  # the widget stays where it is
        self.pin_place: list[int] | None = None
        self.visible = 0.0  # height of the page that is not cut away
        self.keeps_top = False  # only the program that owns the widget looks after its place
        self.view = "panel"
        self.sizing = threading.Lock()
        self.height = SIZES["panel"][1]  # wanted height of the panel
        self.growing = False
        if WINDOWS:
            _u.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
            threading.Thread(target=self._watch, daemon=True).start()

    def _watch(self) -> None:
        before = None
        while True:
            hwnd = _u.GetForegroundWindow()
            if hwnd != before and self.keeps_top and self.widget and hwnd != self.widget:
                self.on_top()  # another window that stays on top may have covered it
            before = hwnd
            if hwnd and hwnd != self.target and _text(_u.GetClassNameW, hwnd) not in _SHELL:
                if _text(_u.GetWindowTextW, hwnd) == WIDGET_TITLE:
                    self.widget = hwnd
                else:
                    self.target = hwnd
            time.sleep(0.15)

    def find_widget(self):
        if self.widget and _u.IsWindow(self.widget):
            return self.widget
        self.widget = next((h for h in _windows() if _text(_u.GetWindowTextW, h) == WIDGET_TITLE), None)
        return self.widget

    def _focus(self, hwnd) -> bool:
        front = _u.GetForegroundWindow()
        if front == hwnd:
            return True
        if _u.IsIconic(hwnd):
            _u.ShowWindow(hwnd, SW_RESTORE)
        # Windows only lets the thread that has the input change the front window.
        mine, theirs = _k.GetCurrentThreadId(), _u.GetWindowThreadProcessId(front, None) if front else 0
        attached = bool(theirs and theirs != mine and _u.AttachThreadInput(mine, theirs, True))
        _u.BringWindowToTop(hwnd)
        _u.SetForegroundWindow(hwnd)
        if attached:
            _u.AttachThreadInput(mine, theirs, False)
        time.sleep(0.05)
        return _u.GetForegroundWindow() == hwnd

    def focus_target(self) -> None:
        """Give the keyboard back to the user's window if the widget has it."""
        if WINDOWS and self.target and _u.IsWindow(self.target):
            if _u.GetForegroundWindow() == self.find_widget():
                self._focus(self.target)

    def under_pointer(self):
        """The top-level window under the user's mouse."""
        point = w.POINT()
        _u.GetCursorPos(ctypes.byref(point))
        hwnd = _u.WindowFromPoint(point)
        return _u.GetAncestor(hwnd, 2) if hwnd else None

    def pointer_on_widget(self) -> bool:
        """The user is clicking the widget, not the window a task works in."""
        hwnd, point = self.find_widget(), w.POINT()
        if not hwnd or _u.IsIconic(hwnd):
            return False
        _u.GetCursorPos(ctypes.byref(point))
        rect = _page(hwnd)
        return rect.left <= point.x < rect.right and rect.top <= point.y < rect.bottom

    def widget_area(self, display) -> tuple[float, float, float, float] | None:
        """Where the widget is on a display, in parts of its width and height."""
        hwnd = self.find_widget() if WINDOWS else None
        if not hwnd or _u.IsIconic(hwnd):
            return None
        rect = _page(hwnd)
        return (
            (rect.left - display.x) / display.width_pt, (rect.top - display.y) / display.height_pt,
            (rect.right - display.x) / display.width_pt, (rect.bottom - display.y) / display.height_pt,
        )  # fmt: skip

    def front_exe(self) -> str | None:
        return _exe(self.target) or None if WINDOWS and self.target else None

    def target_display(self) -> int:
        """Display number of the user's window (main first, then left to right); 0: unknown."""
        if not (WINDOWS and self.target and _u.IsWindow(self.target)):
            return 0
        handles = []
        _u.EnumDisplayMonitors(None, None, _MON(lambda h, *_: handles.append(h) or True), 0)

        def order(h):
            info = _monitor(h)
            return (not info.dwFlags & 1, info.rcMonitor.left, info.rcMonitor.top)

        handles.sort(key=order)
        here = _u.MonitorFromWindow(self.target, 2)
        return handles.index(here) + 1 if here in handles else 0

    def front(self) -> tuple:
        """The window in front and its title; this changes when something has opened."""
        hwnd = _u.GetForegroundWindow()
        return hwnd, _text(_u.GetWindowTextW, hwnd)

    def keep_front(self, hwnd) -> bool:
        """Bring the window the task works in back when something unrelated came up over it."""
        front = _u.GetForegroundWindow()
        if not hwnd or front == hwnd or not _u.IsWindow(hwnd) or _exe(front) == _exe(hwnd):
            return False  # nothing to do, or a dialog of the same app
        if _text(_u.GetClassNameW, front) in _SHELL:
            return False  # the Start menu or the taskbar, opened on purpose
        return self._focus(hwnd)

    def launch(self, *, url: str = "", browser: str | None = None, app: str = "") -> None:
        """Open an https address in a browser, or a known app, and bring it to the front."""
        exe = app or browser or self.front_exe()
        path = app_path(exe) if exe in {"chrome.exe", "msedge.exe", "whale.exe"} else None
        if app.startswith(("shell:", "ms-")):
            before = set(_windows())
            os.startfile(app)
            threading.Thread(target=self._raise_new, args=(before,), daemon=True).start()
            return
        if app:
            subprocess.Popen([app])
        elif path:
            subprocess.Popen([path, url])
        elif browser:
            raise RuntimeError(t("그 브라우저가 설치되어 있지 않습니다.", "That browser is not installed."))
        else:
            os.startfile(url)
            return
        threading.Thread(target=self._raise, args=(exe,), daemon=True).start()

    def _raise_new(self, before: set) -> None:
        """Bring the window that a started app opens to the front."""
        for _ in range(25):
            time.sleep(0.2)
            for hwnd in _windows():
                if hwnd not in before and _text(_u.GetWindowTextW, hwnd):
                    self._focus(hwnd)
                    return

    def _raise(self, exe: str) -> None:
        time.sleep(0.4)
        widget = self.find_widget()
        for hwnd in _windows():
            if hwnd != widget and _text(_u.GetWindowTextW, hwnd) and _exe(hwnd) == exe:
                self._focus(hwnd)
                return

    def press(self, keys: str) -> None:
        """Press a shortcut in the user's window ("ctrl+w", "volumeup*4")."""
        from .engine.act.windows import tap

        if not self.target or not _u.IsWindow(self.target):
            raise RuntimeError(t("작업할 창을 찾지 못했습니다.", "There is no window to work in."))
        if keys == "minimize":
            _u.ShowWindow(self.target, SW_MINIMIZE)
            return
        combo, _, times = keys.partition("*")
        if not combo.startswith(("volume", "win+d")) and not self._focus(self.target):
            raise RuntimeError(t("창을 앞으로 가져오지 못했습니다.", "The window could not be brought to the front."))
        for _ in range(int(times or 1)):
            tap(combo.split("+"))

    def open_widget(self, url: str) -> bool:
        """Show the widget at the top centre of the main monitor."""
        fresh = not self.find_widget()
        if fresh:
            path = app_path("msedge.exe") or app_path("chrome.exe")
            if not path:
                return False
            width, height = SIZES["panel"]
            self.view = "panel"
            self.height = SIZES["panel"][1]
            subprocess.Popen([path, f"--app={url}", f"--window-size={width},{height}"])
            deadline = time.monotonic() + 15
            while not self.find_widget():
                if time.monotonic() > deadline:
                    return False
                time.sleep(0.1)
            time.sleep(0.3)  # the browser places the window once more after it shows
        if _u.IsIconic(self.widget):
            _u.ShowWindow(self.widget, SW_RESTORE)
        self.arrange(self.view, centre=True)  # settings may have been opened meanwhile
        return True

    def arrange(self, view: str, centre: bool = False) -> None:
        """Size the widget for a view and cut away the browser's title bar and borders."""
        hwnd = self.find_widget()
        if not WINDOWS or not hwnd or view not in SIZES:
            return
        self.view = view
        with self.sizing:
            self._arrange(hwnd, self.view, centre)

    def _arrange(self, hwnd, view: str, centre: bool) -> None:
        self._hide_frame(hwnd)
        scale = (_u.GetDpiForWindow(hwnd) or 96) / 96
        width, height = (round(v * scale) for v in SIZES[view])
        if view == "panel":
            height = self._room(hwnd, scale)
        for _ in range(3):  # the browser may answer with a slightly different size
            outer, page = _rect(hwnd), _page(hwnd)
            left, top = page.left, page.top
            if centre:
                area = _monitor(_u.MonitorFromWindow(None, 1)).rcWork
                left, top = area.left + (area.right - area.left - width) // 2, area.top + round(MARGIN * scale)
                if self.pinned and self.pin_place:
                    spot = w.POINT(self.pin_place[0] + width // 2, self.pin_place[1] + 20)
                    if _u.MonitorFromPoint(spot, 0):  # that screen is still connected
                        left, top = self.pin_place
            extra_w = (outer.right - outer.left) - (page.right - page.left)
            extra_h = (outer.bottom - outer.top) - (page.bottom - page.top)
            x, y = left - (page.left - outer.left), top - (page.top - outer.top)
            _u.SetWindowPos(hwnd, HWND_TOPMOST, x, y, width + extra_w, height + extra_h, SWP_SHOWWINDOW | SWP_NOACTIVATE)
            time.sleep(0.06)
            page = _page(hwnd)
            if (page.right - page.left, page.bottom - page.top) == (width, height):
                break
        self._cut(hwnd, round(CORNER * scale))

    def _room(self, hwnd, scale: float) -> int:
        """The panel's wanted height in screen pixels, as far as it fits below its place."""
        area = _monitor(_u.MonitorFromWindow(hwnd, 2)).rcWork
        below = area.bottom - _page(hwnd).top - round(MARGIN * scale)
        most = min(below, round((area.bottom - area.top) * TALLEST))
        return max(round(SIZES["panel"][1] * scale), min(round(self.height * scale), most))

    def fit(self, height: int) -> None:
        """Let the panel grow or shrink smoothly to this height; a newer wish replaces the running one."""
        self.height = max(SIZES["panel"][1], min(height, 4000))
        with self.sizing:
            if self.growing or not WINDOWS or self.view != "panel" or not self.find_widget():
                return
            self.growing = True
        threading.Thread(target=self._grow, daemon=True).start()

    def _grow(self) -> None:
        """Resize the window once and move only the edge of what is visible: a page that is resized in steps trembles."""
        then = time.monotonic()
        while True:
            _d.DwmFlush()  # the next screen refresh
            now = time.monotonic()
            with self.sizing:
                hwnd = self.find_widget()
                if not hwnd or self.view != "panel":
                    self.growing = False
                    return
                scale = (_u.GetDpiForWindow(hwnd) or 96) / 96
                corner, page, goal = round(CORNER * scale), _page(hwnd), self._room(hwnd, scale)
                if page.bottom - page.top < goal:
                    self._tall(hwnd, goal)
                    time.sleep(PAINT_S)
                    then = time.monotonic()
                    continue
                if round(self.visible) == goal:
                    if page.bottom - page.top > goal:
                        self._tall(hwnd, goal)
                    self._cut(hwnd, corner)
                    self.growing = False
                    return
                change = (GROW if goal > self.visible else SHRINK) * scale * min(now - then, 0.05)
                up = goal > self.visible
                self._cut(hwnd, corner, min(goal, self.visible + change) if up else max(goal, self.visible - change))
            then = now

    def _tall(self, hwnd, height: int) -> None:
        outer, page = _rect(hwnd), _page(hwnd)
        extra = (outer.bottom - outer.top) - (page.bottom - page.top)
        flags = SWP_NOMOVE | SWP_NOZORDER | SWP_NOACTIVATE
        _u.SetWindowPos(hwnd, None, 0, 0, outer.right - outer.left, height + extra, flags)

    def _hide_frame(self, hwnd) -> None:
        """Windows draws a border and a shadow for the whole window, also where it is cut away."""
        for attribute, value in ((2, 1), (33, 1), (34, 0xFFFFFFFE)):  # frame drawing off; Windows 11: corners, border
            _d.DwmSetWindowAttribute(w.HWND(hwnd), attribute, ctypes.byref(w.DWORD(value)), 4)

    def _cut(self, hwnd, corner: int, height: float | None = None) -> None:
        """Show only the page, or only this much of its height."""
        outer, page = _rect(hwnd), _page(hwnd)
        self.visible = page.bottom - page.top if height is None else height
        left, top = page.left - outer.left, page.top - outer.top
        right, bottom = page.right - outer.left, top + round(self.visible)
        _u.SetWindowRgn(hwnd, _g.CreateRoundRectRgn(left, top, right + 1, bottom + 1, corner, corner), height is None)

    def drag(self) -> None:
        """Move the widget with the pointer until the mouse button is let go."""
        hwnd = self.find_widget()
        if not hwnd or self.pinned:
            return
        point, start = w.POINT(), _rect(hwnd)
        _u.GetCursorPos(ctypes.byref(point))
        dx, dy = start.left - point.x, start.top - point.y
        deadline = time.monotonic() + 30
        while _u.GetAsyncKeyState(VK_LBUTTON) < 0 and time.monotonic() < deadline:
            _u.GetCursorPos(ctypes.byref(point))
            _u.SetWindowPos(hwnd, None, point.x + dx, point.y + dy, 0, 0, SWP_NOSIZE | SWP_NOACTIVATE | 0x4)
            time.sleep(0.008)

    def mouse_down(self) -> bool:
        return any(_u.GetAsyncKeyState(button) < 0 for button in (1, 2))

    def minimize(self) -> None:
        if hwnd := self.find_widget():
            _u.ShowWindow(hwnd, SW_MINIMIZE)

    def close_widget(self) -> None:
        if hwnd := self.find_widget():
            _u.PostMessageW(hwnd, WM_CLOSE, 0, 0)

    def on_top(self) -> None:
        if hwnd := self.find_widget():
            flags = SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE
            _u.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0, flags)

    def pin(self, on: bool) -> list[int] | None:
        """Fix the widget where it is now, or let it be moved again. Returns the place it is fixed at."""
        self.pinned = on
        hwnd = self.find_widget() if WINDOWS and on else None
        page = _page(hwnd) if hwnd else None
        self.pin_place = [page.left, page.top] if page else None
        return self.pin_place
