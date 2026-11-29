@echo off
setlocal
cd /d "%~dp0"
echo Retouch Studio model comparison 1.8.0 (CPU only)
echo Select photo, output folder, then click one face.
echo Models run one by one. Original photo and Photoshop are not changed.
echo Results stay on your PC. Processing can take several minutes.
echo.
if not exist ".comparison_env\Scripts\python.exe" (
 echo Run 1_SETUP.bat first. If it failed, send a screenshot.
 pause
 exit /b 1
)
".comparison_env\Scripts\python.exe" -u compare.py
 echo.
echo The test has finished. If there was a problem, send this window screenshot.
pause
