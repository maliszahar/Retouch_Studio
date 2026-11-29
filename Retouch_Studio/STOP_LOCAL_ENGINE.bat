@echo off
echo. > "%~dp0stop.flag"
if exist "%~dp0local_engine" echo. > "%~dp0local_engine\stop.flag"
setlocal
title Retouch Studio - stop engine
echo === Retouch Studio: stop the local engine ===
powershell -NoProfile -Command "$c=Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1; if($c){ Stop-Process -Id $c.OwningProcess -Force; Write-Host 'Engine stopped. It was process ID' $c.OwningProcess } else { Write-Host 'Engine is not running.' }"
echo.
echo To start the engine again: double-click START_LOCAL_ENGINE.bat
echo or just reboot the PC - the hidden autostart will run it.
echo.
pause
