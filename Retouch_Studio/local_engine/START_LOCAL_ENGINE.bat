@echo off
setlocal DisableDelayedExpansion
if exist "%~dp0server.py" (cd /d "%~dp0") else (cd /d "%~dp0local_engine")
if /i "%~1"=="--quiet" goto quiet
if not exist "server.py" (echo server.py not found & pause & exit /b 1)
echo === Retouch Studio local engine 2.0.23 ===
echo Keep this window open. Stop: STOP_LOCAL_ENGINE.bat
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%CD%\engine_start.ps1" -Version 2.0.23
set "RC=%errorlevel%"
if not "%RC%"=="0" pause
exit /b %RC%
:quiet
rem No pause, no elevation, no installation; append all startup diagnostics.
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%CD%\engine_start.ps1" -Version 2.0.23 >> "%CD%\engine_launcher.log" 2>&1
exit /b %errorlevel%
