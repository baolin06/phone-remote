@echo off
cd /d "%~dp0"
where py >nul 2>nul
if not errorlevel 1 (
  py -3 "%~dp0remote_server.py" --firewall
  goto :done
)
where python >nul 2>nul
if not errorlevel 1 (
  python "%~dp0remote_server.py" --firewall
  goto :done
)
echo Python 3 not found.
:done
pause