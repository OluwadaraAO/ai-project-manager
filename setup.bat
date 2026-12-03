@echo off
setlocal
cd /d "%~dp0"

rem Find a Python launcher
set "PY=py"
where py >nul 2>nul || set "PY=python"

echo ========================================
echo   AI Project Manager - setup
echo ========================================
echo.
echo Installing the core (capture hook, /plan + /work-board commands,
echo and the desktop icon)...
echo.
%PY% install.py
if errorlevel 1 (
  echo.
  echo Core install failed. Make sure Python 3.9+ is installed and on PATH.
  pause
  exit /b 1
)

echo.
set /p T=Set up the Trello loop now? (y/N):
if /i "%T%"=="y" %PY% loop\setup_trello.py

echo.
set /p M=Set up Teams block-alerts now? (y/N):
if /i "%M%"=="y" %PY% dashboard\setup_teams.py

echo.
echo ========================================
echo   Done.
echo   Start the dashboard from the "AI Project Manager" icon on your Desktop,
echo   or run:  %PY% dashboard\server.py
echo ========================================
pause
