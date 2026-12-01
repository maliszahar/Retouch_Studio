@echo off
setlocal
cd /d "%~dp0"
chcp 65001 >nul
set PYTHONIOENCODING=utf-8
set PYTHONUNBUFFERED=1
set "PY=..\Retouch_Studio_1.9.3\.lasso_env\Scripts\python.exe"
if not exist "%PY%" (
 echo Copy Retouch_Model_Test BESIDE Retouch_Studio_1.9.3, not inside it.
 echo The existing 1.9.3 environment was not found. Send a screenshot.
 pause
 exit /b 1
)
"%PY%" -u compare_all.py
if errorlevel 1 echo Test failed. Please send a screenshot of this window.
echo This window may be closed.
pause
