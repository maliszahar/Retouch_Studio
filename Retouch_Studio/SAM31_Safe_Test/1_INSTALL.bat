@echo off
setlocal
title SAM31 Safe Test 1.0.0
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1" %*
set "RC=%errorlevel%"
pause
exit /b %RC%
