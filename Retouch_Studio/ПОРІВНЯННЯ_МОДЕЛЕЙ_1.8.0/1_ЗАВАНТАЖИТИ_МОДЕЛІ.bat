@echo off
setlocal
cd /d "%~dp0"
echo Retouch Studio model comparison 1.8.0
 echo This installs a separate CPU test environment in this folder.
echo It downloads 3 RTMDet variants and MobileSAM into D:\model AI fotoshop.
echo Total model download is about 630 MB. Internet is required.
echo Existing model files will never be overwritten.
echo.
set "PYEXE=%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
if exist "%PYEXE%" (
 "%PYEXE%" -c "import sys; raise SystemExit(0 if (3,10) <= sys.version_info[:2] < (3,13) else 1)" >nul 2>&1
 if not errorlevel 1 goto localpython
)
py -3.12 -c "import sys" >nul 2>&1 && (py -3.12 -m venv .comparison_env & goto install)
py -3.11 -c "import sys" >nul 2>&1 && (py -3.11 -m venv .comparison_env & goto install)
py -3.10 -c "import sys" >nul 2>&1 && (py -3.10 -m venv .comparison_env & goto install)
echo ERROR: Python 3.10-3.12 not found.
goto failed
:localpython
"%PYEXE%" -m venv .comparison_env
:install
if not exist ".comparison_env\Scripts\python.exe" goto failed
".comparison_env\Scripts\python.exe" -m pip install --no-cache-dir "numpy==1.26.4" "opencv-python-headless==4.10.0.84" "onnxruntime==1.20.1"
if errorlevel 1 goto failed
".comparison_env\Scripts\python.exe" -c "import tkinter,cv2,numpy,onnxruntime; print('Libraries ready')"
if errorlevel 1 goto failed
".comparison_env\Scripts\python.exe" -u model_setup.py
if errorlevel 1 goto failed
echo.
echo SUCCESS. You can now run 2_COMPARE.bat.
pause
exit /b 0
:failed
echo.
echo Some setup step failed. Send a screenshot of this window.
echo No existing model was changed. Run setup again after fixing the problem.
pause
exit /b 1
