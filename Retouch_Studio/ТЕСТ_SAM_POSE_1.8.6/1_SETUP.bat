@echo off
setlocal
cd /d "%~dp0"
echo Retouch Studio SAM-pose2seg test 1.8.6 - SETUP (CPU)
echo Model size 358 MB, plus about 17 MB upstream source code.
echo Model will be stored in D:\model AI fotoshop.
echo Separate Python libraries may need several GB of disk space.
echo Internet required. Other models, Photoshop and ComfyUI will not be changed.
echo This is GPL-3.0 code and weights, see the README before product use.
echo Press Ctrl+C to cancel, or any key to start.
pause >nul
py -3.12 -c "import sys" >nul 2>&1
if errorlevel 1 (
 echo Python 3.12 not found. Send a screenshot of this window.
 pause
 exit /b 1
)
if not exist ".sam_env\Scripts\python.exe" (
 py -3.12 -m venv .sam_env
 if errorlevel 1 goto failed
)
".sam_env\Scripts\python.exe" -m pip install --upgrade pip setuptools wheel
if errorlevel 1 goto failed
".sam_env\Scripts\python.exe" -m pip install "torch==2.15.0" "torchvision==0.29.2" "opencv-python-headless==5.1.0.95" "pillow==13.0.0" "scipy==1.17.1" "hydra-core==1.3.8" "iopath==0.1.10" "loguru==0.8.0"
if errorlevel 1 goto failed
".sam_env\Scripts\python.exe" -u setup_model.py
if errorlevel 1 goto failed
".sam_env\Scripts\python.exe" -u check_runtime.py
if errorlevel 1 goto failed
echo Setup completed. Run 2_TEST_SAM_POSE.bat.
pause
exit /b 0
:failed
echo SETUP FAILED. Please send a screenshot of this window.
pause
exit /b 1
