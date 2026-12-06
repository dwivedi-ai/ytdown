@echo off
rem Start ytdown on Windows. First run creates .venv; every run updates yt-dlp.
setlocal
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" goto install
echo First run: setting up...
set "PY=python"
where py >nul 2>nul && set "PY=py -3"
%PY% -m venv .venv
if errorlevel 1 (
  echo.
  echo Python 3.9 or newer is required. Get it from https://www.python.org/downloads/
  echo Tick "Add python.exe to PATH" during install, then run this again.
  pause
  exit /b 1
)
:install
".venv\Scripts\python.exe" -m pip install -q --disable-pip-version-check -U -r requirements.txt
if errorlevel 1 echo warning: couldn't update yt-dlp (offline?), using the installed version
".venv\Scripts\python.exe" -m ytdown %*
pause
