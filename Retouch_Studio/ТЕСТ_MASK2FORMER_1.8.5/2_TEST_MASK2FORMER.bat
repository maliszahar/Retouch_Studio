@echo off
setlocal
cd /d "%~dp0"
echo Retouch Studio Mask2Former test 1.8.5 (CPU only)
if not exist ".mask2_env\Scripts\python.exe" (
 echo Run 1_SETUP.bat first.
 pause
 exit /b 1
)
".mask2_env\Scripts\python.exe" -u test_mask2former.py
set "result=%errorlevel%"
echo.
if not "%result%"=="0" echo TEST FAILED. Send result.txt or a screenshot of this window.
pause
exit /b %result%
