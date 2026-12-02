@echo off
setlocal
cd /d "%~dp0"
chcp 65001 >nul
set PYTHONIOENCODING=utf-8
set PYTHONUNBUFFERED=1
set "PY=..\Retouch_Studio_1.9.3\.lasso_env\Scripts\python.exe"
if not exist "%PY%" (
 echo Retouch Studio 1.9.8: the 1.9.3 environment was not found.
 echo Copy the whole Retouch_Lasso folder BESIDE the Retouch_Studio_1.9.3 folder.
 echo Do not move or delete Retouch_Studio_1.9.3. If it is there and still fails,
 echo please send a screenshot of this window and the folder containing both.
 pause
 exit /b 1
)
if not exist "mask_lasso.py" goto missing
if not exist "lasso_core.py" goto missing
if not exist "livewire.py" goto missing
"%PY%" -u mask_lasso.py %*
if errorlevel 1 goto failed
exit /b 0
:missing
echo Files are missing. Copy the whole Retouch_Lasso folder again.
pause
exit /b 1
:failed
echo Lasso could not start. Please send a screenshot of this window.
pause
exit /b 1
