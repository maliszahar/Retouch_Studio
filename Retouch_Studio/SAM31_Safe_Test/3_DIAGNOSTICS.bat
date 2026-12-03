@echo off
setlocal
title SAM31 Safe Test 1.0.0
if not exist "%~dp0runtime\venv\Scripts\python.exe" (
  echo Run 1_INSTALL.bat first.
  pause
  exit /b 1
)
"%~dp0runtime\venv\Scripts\python.exe" "%~dp0run_cli.py" --mode diagnose
set "RC=%errorlevel%"
pause
exit /b %RC%
