@echo off
setlocal
cd /d "%~dp0"
where py >nul 2>nul
if not errorlevel 1 (
  start "" /min py -3 "%~dp0remote_server.py" --open
  exit /b 0
)
where python >nul 2>nul
if not errorlevel 1 (
  start "" /min python "%~dp0remote_server.py" --open
  exit /b 0
)
echo Python 3 not found. Please install it from https://www.python.org/downloads/
pause
exit /b 1