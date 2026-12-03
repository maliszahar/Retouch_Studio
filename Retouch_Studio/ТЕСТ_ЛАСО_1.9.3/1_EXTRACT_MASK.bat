@echo off
setlocal
cd /d "%~dp0"
chcp 65001 >nul
set PYTHONIOENCODING=utf-8
set PYTHONUNBUFFERED=1
echo Retouch Studio 1.9.3 - extract_mask.py
if not exist ".lasso_env\Scripts\python.exe" (
 echo First run 0_SETUP_1.9.3.bat
 pause
 exit /b 1
)
".lasso_env\Scripts\python.exe" -u extract_mask.py %*
if errorlevel 1 (
 echo.
 echo Something went wrong. Please send a screenshot of this window.
 pause
 exit /b 1
)
echo.
echo Next: 2_LASSO.bat
pause
exit /b 0
