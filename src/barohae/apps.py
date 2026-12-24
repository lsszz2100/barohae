"""Installed apps and the user's folders by the names people say."""

from __future__ import annotations

import json
import os
import re
import subprocess
import threading

from .paths import data_dir

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
FOLDERS = {
    "다운로드": "Downloads", "문서": "Personal", "내문서": "Personal", "바탕화면": "Desktop", "사진": "My Pictures",
    "음악": "My Music", "동영상": "My Video", "내pc": "MyComputerFolder", "내컴퓨터": "MyComputerFolder",
    "휴지통": "RecycleBinFolder", "downloads": "Downloads", "documents": "Personal", "mydocuments": "Personal", "desktop": "Desktop",
    "pictures": "My Pictures", "photos": "My Pictures", "music": "My Music", "videos": "My Video", "thispc": "MyComputerFolder",
    "mycomputer": "MyComputerFolder", "recyclebin": "RecycleBinFolder", "trash": "RecycleBinFolder",
}  # fmt: skip
PROGRAMS = {
    "notepad": "notepad.exe", "calculator": "calc.exe", "calc": "calc.exe", "paint": "mspaint.exe", "explorer": "explorer.exe",
    "fileexplorer": "explorer.exe", "taskmanager": "taskmgr.exe", "settings": "ms-settings:",
}  # fmt: skip
ALIAS = {
    "크롬": "googlechrome", "구글크롬": "googlechrome", "chrome": "googlechrome", "edge": "microsoftedge", "엣지": "microsoftedge", "에지": "microsoftedge",
    "웨일": "네이버웨일", "카톡": "카카오톡", "텔레그램": "telegram", "디스코드": "discord", "피그마": "figma",
    "엑셀": "excel", "워드": "word", "파워포인트": "powerpoint", "피피티": "powerpoint", "아웃룩": "outlook",
    "비주얼스튜디오코드": "visualstudiocode", "브이에스코드": "visualstudiocode", "스팀": "steam", "줌": "zoom",
    "슬랙": "slack", "노션": "notion", "포토샵": "adobephotoshop", "프리미어": "adobepremierepro", "커서": "cursor",
    "kakaotalk": "카카오톡", "whale": "네이버웨일", "vscode": "visualstudiocode", "code": "visualstudiocode",
}  # fmt: skip
_NOT_AN_APP = re.compile(r"uninstall|제거|삭제|manual|documentation|website|웹페이지|faq|release notes", re.I)
_lock = threading.Lock()


def _norm(name: str) -> str:
    return re.sub(r"[\s._()'\"-]", "", name).lower()


def refresh() -> None:
    """Ask Windows for the Start menu's apps. Slow (seconds), so it runs in the background and is kept in a file."""
    script = (
        "[Console]::OutputEncoding=[Text.Encoding]::UTF8;"
        "ConvertTo-Json -Compress @(Get-StartApps | ForEach-Object { ,@($_.Name, $_.AppID) })"
    )
    try:
        done = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script], capture_output=True,
            stdin=subprocess.DEVNULL, creationflags=NO_WINDOW, timeout=60,
        )  # fmt: skip
        found = [[str(n), str(i)] for n, i in json.loads(done.stdout.decode("utf-8"))]
    except (OSError, ValueError, TypeError, subprocess.SubprocessError):
        return
    if found:
        with _lock:
            temp = data_dir() / "apps.tmp"
            temp.write_text(json.dumps(found, ensure_ascii=False), encoding="utf-8")
            os.replace(temp, data_dir() / "apps.json")


def installed() -> dict[str, str]:
    try:
        found = json.loads((data_dir() / "apps.json").read_text(encoding="utf-8"))
        return {_norm(name): app for name, app in found if not _NOT_AN_APP.search(name)}
    except (OSError, ValueError, TypeError):
        return {}


def find(name: str) -> str:
    """What to hand to Windows to open this app or folder, or "" when the name is unknown or unclear."""
    wanted = re.sub(r"(?:폴더|앱|어플|프로그램|folder|app|application|program)$", "", _norm(name))
    if wanted in FOLDERS:
        return f"shell:{FOLDERS[wanted]}"
    if wanted in PROGRAMS:
        return PROGRAMS[wanted]
    apps = installed()
    wanted = ALIAS.get(wanted, wanted)
    if len(wanted) < 2:
        return ""
    if wanted in apps:
        return f"shell:AppsFolder\\{apps[wanted]}"
    versions = [app for key, app in apps.items() if re.fullmatch(re.escape(wanted) + r"[\d]*(?:64bit|32bit|x64)?", key)]
    return f"shell:AppsFolder\\{versions[0]}" if len(versions) == 1 else ""
