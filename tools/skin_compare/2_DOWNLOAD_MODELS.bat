@echo off
setlocal DisableDelayedExpansion
chcp 65001 >nul
title Retouch Skin Compare 1.0.0
set "PYTHONPATH="
set "PYTHONHOME="
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
if not exist "%~dp0runtime\venv\Scripts\python.exe" (echo Run 1_INSTALL.bat first. & pause & exit /b 1)
"%~dp0runtime\venv\Scripts\python.exe" -s "%~dp0download_models.py" %*
set "RC=%errorlevel%"
pause
exit /b %RC%
