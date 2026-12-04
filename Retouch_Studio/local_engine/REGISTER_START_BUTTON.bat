@echo off
setlocal DisableDelayedExpansion
echo === Retouch Studio 2.0.20: Photoshop launch button, no admin ===
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0register_engine.ps1"
set "RC=%errorlevel%"
if not "%RC%"=="0" echo Setup did not complete. See the error above.
pause
exit /b %RC%
