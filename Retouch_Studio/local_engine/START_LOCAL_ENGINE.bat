@echo off
setlocal
cd /d "%~dp0local_engine"
echo === Retouch Studio local engine ===
echo Step 1/3: checking if the engine is already running...

powershell -NoProfile -Command "try{ (New-Object Net.Sockets.TcpClient('127.0.0.1',8765)).Close(); exit 0 }catch{ exit 1 }" >nul 2>&1
if not errorlevel 1 (
  echo.
  echo The engine is ALREADY RUNNING on port 8765. Nothing to start.
  echo This window closes in 5 seconds. You can minimize it any time.
  timeout /t 5 >nul
  exit /b 0
)

echo Step 2/3: looking for Python 3.10 - 3.12...
set PYEXE="%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
if exist %PYEXE% (
  %PYEXE% -c "import sys; raise SystemExit(0 if (3,10) <= sys.version_info[:2] < (3,13) else 1)" >nul 2>&1
  if not errorlevel 1 goto start
)
call :trylauncher 3.12 && goto start
call :trylauncher 3.11 && goto start
call :trylauncher 3.10 && goto start
echo.
echo PROBLEM: Python 3.10, 3.11, or 3.12 was not found.
echo Checked: %LOCALAPPDATA%\Programs\Python\Python312\python.exe and the Python launcher.
echo Send this window text to the developer.
echo.
pause
exit /b 1

:start
echo Step 3/3: starting the engine (this window must stay OPEN while retouching).
%PYEXE% server.py
echo.
echo === The engine stopped. ===
echo If you closed this window yourself - that is fine.
echo If it stopped by itself, send this window text to the developer.
pause
exit /b 0

:trylauncher
set "PYEXE=py -%~1"
%PYEXE% -c "import sys; raise SystemExit(0 if (3,10) <= sys.version_info[:2] < (3,13) else 1)" >nul 2>&1
if errorlevel 1 exit /b 1
exit /b 0
