@echo off
setlocal
cd /d "%~dp0"
echo === Retouch Studio 2.0.32: connect existing SAM31 Safe Test ===
echo This does not install anything or change your test environment/model.
powershell -NoProfile -STA -ExecutionPolicy Bypass -File "%~dp0configure_sam31.ps1"
set "RC=%errorlevel%"
pause
exit /b %RC%
