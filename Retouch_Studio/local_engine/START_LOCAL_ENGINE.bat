@echo off
setlocal enabledelayedexpansion
set PYTHONUNBUFFERED=1
if exist "%~dp0server.py" (cd /d "%~dp0") else (cd /d "%~dp0local_engine")
if not exist "server.py" (echo server.py not found & pause & exit /b 1)
echo === Retouch Studio local engine 2.0.13 ===
echo THIS WINDOW IS THE ENGINE. Minimize it, do NOT close it while retouching.
echo Step 1/4: checking if the engine is already running...

:: Check /health engine_build on port 8765. If an OLD engine (not 2.0.13) is
:: listening, STOP it (STOP_LOCAL_ENGINE logic) before we start.
set "OLD_ENGINE=0"
set "HEALTH_JSON="
powershell -NoProfile -Command "try{
  \$r = Invoke-WebRequest -Uri 'http://127.0.0.1:8765/health' -UseBasicParsing -TimeoutSec 3;
  \$j = \$r.Content | ConvertFrom-Json;
  Write-Output (\$j.engine_build);
} catch { }" 2>nul
set "HEALTH_JSON=%HEALTH_JSON%"
if not "%HEALTH_JSON%"=="" if not "%HEALTH_JSON%"=="2.0.13" (
  echo.
  echo DETECTED OLD ENGINE on port 8765: build "%HEALTH_JSON%" (need 2.0.13).
  echo Stopping the old engine now (STOP_LOCAL_ENGINE logic)...
  call :kill_old_engine
  set "OLD_ENGINE=1"
  echo Old engine stopped. Waiting 1 s for the port to free...
  timeout /t 1 /nobreak >nul
)

:: Fallback: if /health failed but the port is still open, force-kill anyway.
powershell -NoProfile -Command "try{ (New-Object Net.Sockets.TcpClient('127.0.0.1',8765)).Close(); exit 0 }catch{ exit 1 }" >nul 2>&1
if not errorlevel 1 (
  echo.
  echo An engine is STILL listening on port 8765. Stopping it...
  call :kill_old_engine
  timeout /t 1 /nobreak >nul
)

echo Step 2/4: looking for Python 3.10 - 3.12...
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
echo Step 3/4: starting the engine 2.0.13 (this window must stay OPEN while retouching).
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

:kill_old_engine
:: Kill python.exe on port 8765 AND its parent cmd.exe watchdog so a hidden
:: watchdog from another folder cannot respawn the old engine.
powershell -NoProfile -Command "
try {
  \$conns = Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue;
  if (\$conns) {
    foreach (\$c in \$conns) {
      \$proc = Get-Process -Id \$c.OwningProcess -ErrorAction SilentlyContinue;
      if (\$proc) {
        \$ppid = \$proc.ParentId;
        if (\$ppid -gt 0) {
          Stop-Process -Id \$ppid -Force -ErrorAction SilentlyContinue;
        }
        Stop-Process -Id \$c.OwningProcess -Force -ErrorAction SilentlyContinue;
        Write-Host 'Stopped old engine (PID' \$c.OwningProcess '+ parent' \$ppid ')';
      }
    }
  } else {
    Write-Host 'No engine listening on port 8765.';
  }
} catch { Write-Host ('Stop failed: ' + \$_.Exception.Message) }
"
:: Also write stop.flag into the running engine's directory (best effort).
powershell -NoProfile -Command "
try {
  \$conns = Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue;
  if (\$conns) {
    \$proc = Get-Process -Id \$conns[0].OwningProcess -ErrorAction SilentlyContinue;
    if (\$proc) {
      \$dir = (Get-Process -Id \$proc.Id).Path;
      if (\$dir) {
        \$engineDir = Split-Path \$dir -Parent;
        Set-Content -Path (Join-Path \$engineDir 'stop.flag') -Value 'stop' -Encoding ASCII -ErrorAction SilentlyContinue;
      }
    }
  }
} catch {}
"
exit /b 0
