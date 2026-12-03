@echo off
setlocal
cd /d "%~dp0"
echo Retouch Studio 1.8.8 - SETUP RF-DETR and SAM 2.1 (CPU)
echo Models: 264 MB total in D:\model AI fotoshop.
echo Separate Python environment is created in this test folder.
echo Internet and Python 3.12 x64 are required.
echo Existing models, Photoshop, ComfyUI and original photos are not modified.
echo Press Ctrl+C to cancel, or any key to start.
pause >nul
py -3.12 -c "import sys; assert sys.maxsize > 2**32" >nul 2>&1
if errorlevel 1 (
 echo Python 3.12 64-bit was not found.
 goto failed
)
if not exist ".rf_sam_env\Scripts\python.exe" (
 py -3.12 -m venv .rf_sam_env
 if errorlevel 1 goto failed
)
".rf_sam_env\Scripts\python.exe" -m pip install "numpy==2.3.5" "pillow==13.0.0" "onnxruntime==1.32.0"
if errorlevel 1 goto failed
".rf_sam_env\Scripts\python.exe" -c "import tkinter, numpy, PIL, onnxruntime; print('Libraries OK')"
if errorlevel 1 goto failed
".rf_sam_env\Scripts\python.exe" -u models.py
if errorlevel 1 goto failed
".rf_sam_env\Scripts\python.exe" -u check_runtime.py
if errorlevel 1 goto failed
echo SETUP OK. Run 2_TEST_RF_SAM2.bat.
pause
exit /b 0
:failed
echo SETUP FAILED. Please send a screenshot of this window.
pause
exit /b 1
