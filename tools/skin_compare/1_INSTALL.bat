@echo off
setlocal DisableDelayedExpansion
chcp 65001 >nul
title Retouch Skin Compare 1.0.0
set "PYTHONPATH="
set "PYTHONHOME="
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1" %*
set "RC=%errorlevel%"
pause
exit /b %RC%
