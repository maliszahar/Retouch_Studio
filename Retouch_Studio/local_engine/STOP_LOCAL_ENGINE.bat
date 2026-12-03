@echo off
setlocal
title Retouch Studio - stop engine
echo === Retouch Studio: stop the local engine ===
echo.

:: 2.0.11: kill BOTH the python.exe on port 8765 AND its parent cmd.exe
:: watchdog — otherwise a hidden RS_ENGINE_HIDDEN_START.vbs from another
:: folder respawns the old engine 1.7.5 in 3 s. Also write stop.flag into
:: the running engine's directory so a local watchdog sees it too.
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
        Write-Host 'Engine stopped. Process ID' \$c.OwningProcess '(+ parent' \$ppid ')';
      }
    }
  } else {
    Write-Host 'Engine is not running.';
  }
} catch {
  Write-Host ('Stop failed: ' + \$_.Exception.Message);
}
"

:: Best effort: find the running engine's directory and drop stop.flag there.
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

echo. > "%~dp0stop.flag"
if exist "%~dp0local_engine" echo. > "%~dp0local_engine\stop.flag"

echo.
echo To start the engine again: double-click START_LOCAL_ENGINE.bat
echo or just reboot the PC - the hidden autostart will run it.
echo.
pause
