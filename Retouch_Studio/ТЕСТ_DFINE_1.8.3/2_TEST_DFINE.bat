@echo off
setlocal
cd /d "%~dp0"
echo Retouch Studio D-FINE test 1.8.3 (CPU only)
if not exist ".dfine_env\Scripts\python.exe" (
 echo Run 1_SETUP.bat first.
 pause
 exit /b 1
)
".dfine_env\Scripts\python.exe" -u test_dfine.py
set "result=%errorlevel%"
echo.
if not "%result%"=="0" echo TEST FAILED. Send the result.txt or a screenshot of this window.
pause
exit /b %result%
