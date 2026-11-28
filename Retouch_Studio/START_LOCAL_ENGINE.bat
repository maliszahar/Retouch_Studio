@echo off
setlocal
cd /d "%~dp0local_engine"
:: Якщо рушій уже працює (порт 8765 слухається) — другий примірник не треба.
netstat -ano | findstr ":8765" | findstr /i "LISTENING" >nul 2>&1
if not errorlevel 1 (
  echo Retouch Studio engine is ALREADY RUNNING (port 8765). Nothing to do.
  timeout /t 4 >nul
  exit /b 0
)
set PYEXE="%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
if exist %PYEXE% (
  %PYEXE% -c "import sys; raise SystemExit(0 if (3,10) <= sys.version_info[:2] < (3,13) else 1)" >nul 2>&1
  if not errorlevel 1 goto start
)
call :trylauncher 3.12 && goto start
call :trylauncher 3.11 && goto start
call :trylauncher 3.10 && goto start
echo Python 3.10, 3.11, or 3.12 was not found.
echo Checked: %LOCALAPPDATA%\Programs\Python\Python312\python.exe and the Python launcher.
pause
exit /b 1
:start
echo Starting Retouch Studio local engine with %PYEXE%
%PYEXE% server.py
if errorlevel 1 pause
exit /b 0
:trylauncher
set "PYEXE=py -%~1"
%PYEXE% -c "import sys; raise SystemExit(0 if (3,10) <= sys.version_info[:2] < (3,13) else 1)" >nul 2>&1
if errorlevel 1 exit /b 1
exit /b 0
