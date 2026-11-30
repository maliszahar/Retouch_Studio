@echo off
setlocal
cd /d "%~dp0"
echo Retouch Studio Mask2Former test 1.8.5 - SETUP (CPU)
echo Installs a separate Python environment in this folder.
echo Downloads model files to D:\model AI fotoshop\Mask2Former_Large.
echo Model size 866 MB. Libraries and installation may need several GB.
echo Existing models, Photoshop, ComfyUI and original photos are not modified.
echo Press Ctrl+C to cancel, or any key to start.
pause >nul
py -3.12 -c "import sys" >nul 2>&1
if errorlevel 1 (
 echo Python 3.12 not found. Send a screenshot of this window.
 pause
 exit /b 1
)
if not exist ".mask2_env\Scripts\python.exe" (
 py -3.12 -m venv .mask2_env
 if errorlevel 1 goto failed
)
".mask2_env\Scripts\python.exe" -m pip install "torch==2.15.0" "torchvision==0.29.2" "transformers==4.57.3" "opencv-python-headless==5.1.0.95" "pillow==13.0.0" "scipy==1.17.1"
if errorlevel 1 goto failed
".mask2_env\Scripts\python.exe" -c "import cv2, numpy, torch, tkinter, scipy; from transformers import AutoImageProcessor, Mask2FormerForUniversalSegmentation, Mask2FormerConfig; from transformers.models.mask2former.modeling_mask2former import Mask2FormerLoss; Mask2FormerLoss(Mask2FormerConfig(), {}); print('Mask2Former dependency check OK')"
if errorlevel 1 goto failed
".mask2_env\Scripts\python.exe" -u download_model.py
if errorlevel 1 goto failed
echo Setup completed. Run 2_TEST_MASK2FORMER.bat.
pause
exit /b 0
:failed
echo SETUP FAILED. Please send a screenshot of this window.
pause
exit /b 1
