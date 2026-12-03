@echo off
setlocal
set PYTHONUNBUFFERED=1
if exist "%~dp0server.py" (cd /d "%~dp0") else (cd /d "%~dp0local_engine")
if not exist "server.py" (echo server.py not found & pause & exit /b 1)
echo === Retouch Studio local engine 2.0.15 ===
powershell -NoProfile -ExecutionPolicy Bypass -File "%CD%\engine_control.ps1" -Action Prepare -Version 2.0.15
set "CONTROL_RC=%errorlevel%"
if "%CONTROL_RC%"=="0" exit /b 0
if not "%CONTROL_RC%"=="10" (pause & exit /b 1)
set PYEXE="%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
if exist %PYEXE% (
  %PYEXE% -c "import sys; raise SystemExit(0 if (3,10) <= sys.version_info[:2] < (3,13) else 1)" >nul 2>&1
  if not errorlevel 1 goto serve
)
call :trylauncher 3.12 && goto serve
call :trylauncher 3.11 && goto serve
call :trylauncher 3.10 && goto serve
echo Python 3.10 - 3.12 not found. Install the existing engine requirements.
pause
exit /b 1
:serve
if exist "stop.flag" exit /b 0
echo Starting Retouch Studio 2.0.15. Keep this window open.
%PYEXE% server.py
set "RC=%errorlevel%"
if exist "stop.flag" exit /b 0
if "%RC%"=="0" exit /b 0
echo %date% %time% engine exited, code %RC% >> engine_log.txt
echo Engine failed. Retry in 3 seconds. Close this window to stop.
timeout /t 3 /nobreak >nul
goto serve
:trylauncher
set "PYEXE=py -%~1"
%PYEXE% -c "import sys; raise SystemExit(0 if (3,10) <= sys.version_info[:2] < (3,13) else 1)" >nul 2>&1
exit /b %errorlevel%
