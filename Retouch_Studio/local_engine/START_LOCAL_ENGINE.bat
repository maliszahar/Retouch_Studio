@echo off
setlocal
set PYTHONUNBUFFERED=1
if exist "%~dp0server.py" (cd /d "%~dp0") else (cd /d "%~dp0local_engine")
if not exist "server.py" (echo server.py not found & pause & exit /b 1)
echo === Retouch Studio local engine ===
echo THIS WINDOW IS THE ENGINE. Minimize it, do NOT close it while retouching.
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
echo %date% %time% START bat: Python not found >> engine_log.txt
echo Checked: %LOCALAPPDATA%\Programs\Python\Python312\python.exe and the Python launcher.
echo Send this window text to the developer.
echo.
pause
exit /b 1

:start
echo Step 3/3: starting the engine (this window must stay OPEN while retouching).
echo WATCHDOG ON: if the engine stops by itself, it restarts automatically in 3 s.
echo To stop the engine for real: close this window or press Ctrl+C here.
echo.

:serve
if exist "stop.flag" (del "stop.flag" & echo === STOP requested - engine halted. Close this window. === & timeout /t 2 /nobreak >nul & goto :eof)
%PYEXE% server.py
set RC=%errorlevel%
echo %date% %time% engine exited, code %RC% >> engine_log.txt
echo.
echo === The engine stopped (exit code %RC%). Restarting in 3 seconds... ===
echo If you meant to stop it, close this window now. Otherwise just wait - the
echo panel chip will turn green by itself once the engine is back.
timeout /t 3 /nobreak >nul
goto serve

:trylauncher
set "PYEXE=py -%~1"
%PYEXE% -c "import sys; raise SystemExit(0 if (3,10) <= sys.version_info[:2] < (3,13) else 1)" >nul 2>&1
if errorlevel 1 exit /b 1
exit /b 0
