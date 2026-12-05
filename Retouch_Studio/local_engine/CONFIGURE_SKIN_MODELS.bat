@echo off
setlocal DisableDelayedExpansion
cd /d "%~dp0"
echo === Retouch Studio 2.0.35: connect existing Sapiens2 models ===
echo No installations, downloads, weight changes or SAM changes.
powershell.exe -NoLogo -NoProfile -STA -ExecutionPolicy Bypass -File "%~dp0configure_skin_models.ps1"
set "RC=%errorlevel%"
pause
exit /b %RC%
