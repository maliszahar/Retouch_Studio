@echo off
setlocal
cd /d "%~dp0"
echo Retouch Studio experimental FOREGROUND MASK test 1.7.9
echo This is not one-person segmentation and does not retouch anything.
echo The test uses CPU; the model may take several minutes and several GB RAM.
echo No photo is uploaded. You choose where to save a separate preview PNG.
echo.
if not exist ".mask_test_env\Scripts\python.exe" (
 echo Run the setup file first. If setup failed, send its screenshot.
 pause
 exit /b 1
)
".mask_test_env\Scripts\python.exe" -u preview.py
echo.
echo If there was an error, send a screenshot of this window.
pause
