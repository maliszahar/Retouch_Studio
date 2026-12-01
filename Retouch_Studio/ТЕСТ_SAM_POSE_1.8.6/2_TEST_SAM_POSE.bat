@echo off
setlocal
cd /d "%~dp0"
echo Retouch Studio SAM-pose2seg test 1.8.6 (CPU only)
if not exist ".sam_env\Scripts\python.exe" (
 echo Run 1_SETUP.bat first.
 pause
 exit /b 1
)
".sam_env\Scripts\python.exe" -u test_sam_pose.py
set "result=%errorlevel%"
echo.
if not "%result%"=="0" echo TEST FAILED. Send result.txt or screenshot of this window.
pause
exit /b %result%
