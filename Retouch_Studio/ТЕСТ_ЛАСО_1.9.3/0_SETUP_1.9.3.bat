@echo off
setlocal
cd /d "%~dp0"
chcp 65001 >nul
set PYTHONIOENCODING=utf-8
set PYTHONUNBUFFERED=1
echo Retouch Studio 1.9.3 - SETUP of the lasso test
echo A separate Python environment .lasso_env is created IN THIS FOLDER.
echo Plugin, engine, models, Photoshop and photos are NOT changed. No models are downloaded.
echo Internet and Python 3.12 64-bit are required. About 120 MB of libraries.
echo Press Ctrl+C to cancel, or any key to start.
pause >nul
py -3.12 -c "import sys; assert sys.maxsize > 2**32" >nul 2>&1
if errorlevel 1 (
 echo Python 3.12 64-bit was not found.
 goto failed
)
if not exist ".lasso_env\Scripts\python.exe" (
 py -3.12 -m venv .lasso_env
 if errorlevel 1 goto failed
)
".lasso_env\Scripts\python.exe" -m pip install -r requirements_193.txt
if errorlevel 1 goto failed
".lasso_env\Scripts\python.exe" -c "import tkinter, numpy, cv2, skimage, PIL; print('Libraries OK')"
if errorlevel 1 goto failed
".lasso_env\Scripts\python.exe" -u selftest_lasso.py
if errorlevel 1 goto failed
echo.
echo SETUP OK. Next: 1_EXTRACT_MASK.bat
pause
exit /b 0
:failed
echo SETUP FAILED. Please send a screenshot of this window.
pause
exit /b 1
