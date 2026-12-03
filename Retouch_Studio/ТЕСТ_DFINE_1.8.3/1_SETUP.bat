@echo off
setlocal
cd /d "%~dp0"
echo Retouch Studio D-FINE test 1.8.3 - setup (CPU)
echo This installs a separate Python environment in this folder.
echo Internet needed. Several GB of libraries may be downloaded or installed.
echo Existing models, Photoshop and ComfyUI will not be modified.
echo Press Ctrl+C to cancel, or any key to start.
pause >nul
py -3.12 -c "import sys" >nul 2>&1
if errorlevel 1 (
 echo Python 3.12 not found. Send a screenshot of this window.
 pause
 exit /b 1
)
if not exist ".dfine_env\Scripts\python.exe" (
 py -3.12 -m venv .dfine_env
 if errorlevel 1 goto failed
)
".dfine_env\Scripts\python.exe" -m pip install "dfine-seg==0.8.0" "torch==2.15.0" "torchvision==0.29.2"
if errorlevel 1 goto failed
".dfine_env\Scripts\python.exe" -c "import cv2, numpy, torch; from dfine_seg import load_model; import tkinter; print('Imports OK. Torch:', torch.__version__)"
if errorlevel 1 goto failed
echo Setup completed. Run 2_TEST_DFINE.bat.
pause
exit /b 0
:failed
echo SETUP FAILED. Please send a screenshot of this window.
pause
exit /b 1
