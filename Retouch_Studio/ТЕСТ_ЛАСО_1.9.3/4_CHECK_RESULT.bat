@echo off
setlocal
cd /d "%~dp0"
chcp 65001 >nul
set PYTHONIOENCODING=utf-8
set PYTHONUNBUFFERED=1
echo Retouch Studio 1.9.3 - check_mask_edit.py
if not exist ".lasso_env\Scripts\python.exe" (
 echo First run 0_SETUP_1.9.3.bat
 pause
 exit /b 1
)
".lasso_env\Scripts\python.exe" -u check_mask_edit.py %*
if errorlevel 1 (
 echo.
 echo Something went wrong. Please send a screenshot of this window.
 pause
 exit /b 1
)
echo.
echo Send report.txt from the _check folder.
pause
exit /b 0
