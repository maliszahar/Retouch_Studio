@echo off
setlocal DisableDelayedExpansion
chcp 65001 >nul
title Retouch Photo Test 1.2.0
powershell.exe -NoProfile -ExecutionPolicy Bypass -STA -File "%~dp0start_photo_test.ps1"
set "RC=%errorlevel%"
echo.
pause
exit /b %RC%
