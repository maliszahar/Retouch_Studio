@echo off
setlocal
if exist "%~dp0server.py" (cd /d "%~dp0") else (cd /d "%~dp0local_engine")
powershell -NoProfile -ExecutionPolicy Bypass -File "%CD%\engine_control.ps1" -Action Stop
set "RC=%errorlevel%"
echo To restart: START_LOCAL_ENGINE.bat
pause
exit /b %RC%
