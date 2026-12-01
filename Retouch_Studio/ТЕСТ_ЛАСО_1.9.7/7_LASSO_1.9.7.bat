@echo off
setlocal
cd /d "%~dp0"
chcp 65001 >nul
set PYTHONIOENCODING=utf-8
set PYTHONUNBUFFERED=1
echo Retouch Studio 1.9.7 - single-folder lasso test
if not exist "..\.lasso_env\Scripts\python.exe" (
 echo Copy the WHOLE Retouch_Studio_1.9.7 FOLDER into the existing 1.9.3 folder.
 echo The folder must be beside 2_LASSO.bat and 5_LASSO_1.9.5.bat.
 echo The existing 1.9.3 .lasso_env must be in that parent folder.
 pause
 exit /b 1
)
if not exist "mask_lasso_197.py" goto missing
if not exist "lasso_core_197.py" goto missing
if not exist "livewire_197.py" goto missing
"..\.lasso_env\Scripts\python.exe" -u mask_lasso_197.py
if errorlevel 1 goto failed
echo Window closed.
pause
exit /b 0
:missing
echo Missing files. Copy the WHOLE Retouch_Studio_1.9.7 folder again.
pause
exit /b 1
:failed
echo Test failed. Please send a screenshot of this window.
pause
exit /b 1
