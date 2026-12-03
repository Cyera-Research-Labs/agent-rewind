@echo off
rem Start Agent Rewind on Windows. Double-click this file.
rem It reads your coding-agent history on this computer and uploads nothing.
setlocal
cd /d "%~dp0"
title Agent Rewind

rem Needs Python 3.9 or later. Try the Python launcher first, then python.
set "PY="
py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)" >nul 2>&1
if not errorlevel 1 set "PY=py -3"
if not defined PY (
  python -c "import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)" >nul 2>&1
  if not errorlevel 1 set "PY=python"
)
if not defined PY (
  echo Agent Rewind needs Python 3.9 or later, and this computer does not have it.
  echo Install it from https://www.python.org/downloads/ and double-click this file again.
  goto :end
)

if not exist out mkdir out
set "STAMP="
for /f %%i in ('powershell -NoProfile -Command "Get-Date -Format yyyyMMdd-HHmmss"') do set "STAMP=%%i"
if not defined STAMP set "STAMP=run"
echo Reading your coding-agent history on this computer. Nothing is uploaded.
echo Big histories can take a few minutes. Leave this window open.
echo.
%PY% rewind.py --time-zone auto --output "out\rewind-%STAMP%.html" --open
if errorlevel 1 (
  echo.
  echo Agent Rewind stopped before it finished. The message above says why.
) else (
  echo.
  echo Done. Your replay is open in your browser. It is saved in the out folder.
)

:end
echo.
pause
