@echo off
setlocal
cd /d "%~dp0"
chcp 65001 >nul
set PYTHONIOENCODING=utf-8
set PYTHONUNBUFFERED=1
echo Retouch Studio 1.9.5 - lasso test using 1.9.3 environment
if not exist ".lasso_env\Scripts\python.exe" (
 echo Copy all 4 new files into the EXISTING 1.9.3 folder, next to 2_LASSO.bat.
 echo Then run this BAT from there. First set up 1.9.3 if not already done.
 pause
 exit /b 1
)
if not exist "mask_lasso_195.py" goto missing
if not exist "lasso_core_195.py" goto missing
if not exist "livewire_195.py" goto missing
".lasso_env\Scripts\python.exe" -u mask_lasso_195.py
if errorlevel 1 goto failed
echo Window closed.
pause
exit /b 0
:missing
echo Missing files. Copy all 4 files into the EXISTING 1.9.3 folder.
pause
exit /b 1
:failed
echo Test failed. Please send a screenshot of this window.
pause
exit /b 1
