@echo off
setlocal
cd /d "%~dp0"
echo Retouch Studio 1.8.8 - RF-DETR and SAM 2.1 test (CPU)
if not exist ".rf_sam_env\Scripts\python.exe" (
 echo Please run 1_SETUP.bat first.
 pause
 exit /b 1
)
".rf_sam_env\Scripts\python.exe" -u test_models.py
if errorlevel 1 goto failed
echo Test ended.
pause
exit /b 0
:failed
echo TEST FAILED. Send result.txt or screenshot of this window.
pause
exit /b 1
