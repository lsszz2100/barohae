@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "PY=py -3"
%PY% -c "import sys; sys.exit(sys.version_info < (3, 11))" >nul 2>&1 || set "PY=python"
%PY% -c "import sys; sys.exit(sys.version_info < (3, 11))" >nul 2>&1 || (
  echo Python 3.11 이상이 필요합니다. https://www.python.org/downloads/ 에서 설치해 주세요.
  if not defined BAROHAE_QUIET pause
  exit /b 1
)
if not exist .venv\Scripts\python.exe %PY% -m venv .venv || exit /b 1
.venv\Scripts\python.exe -m pip install --disable-pip-version-check -q -e . || (
  echo 설치하지 못했습니다. 인터넷 연결을 확인해 주세요.
  if not defined BAROHAE_QUIET pause
  exit /b 1
)
if defined BAROHAE_QUIET exit /b 0
powershell -NoProfile -Command "$s = New-Object -ComObject WScript.Shell; foreach ($d in 'Desktop', 'Programs') { $l = $s.CreateShortcut((Join-Path ([Environment]::GetFolderPath($d)) 'Barohae.lnk')); $l.TargetPath = \"$PWD\.venv\Scripts\pythonw.exe\"; $l.Arguments = '-m barohae'; $l.WorkingDirectory = \"$PWD\"; $l.IconLocation = \"$PWD\src\barohae\ui\icon.ico\"; $l.Save() }"
echo 설치가 끝났습니다. 바탕 화면의 Barohae 아이콘으로 실행하세요.
pause
