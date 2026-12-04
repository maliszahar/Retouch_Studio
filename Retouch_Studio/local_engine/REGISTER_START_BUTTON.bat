@echo off
setlocal
echo === Retouch Studio 2.0.18: autostart and Photoshop launch button ===
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0register_engine.ps1"
set "RC=%errorlevel%"
if not "%RC%"=="0" echo Setup did not complete. See the error above.
pause
exit /b %RC%
