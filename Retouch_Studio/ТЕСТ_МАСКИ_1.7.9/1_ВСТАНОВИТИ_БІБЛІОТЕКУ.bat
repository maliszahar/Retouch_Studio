@echo off
setlocal
cd /d "%~dp0"
echo Retouch Studio experimental mask test 1.7.9 - separate environment.
echo This downloads ONNX Runtime from PyPI and installs it only in this folder.
echo Your Photoshop plugin, engine and model files are not modified.
echo.
set "PYEXE=%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
if exist "%PYEXE%" (
  "%PYEXE%" -c "import sys; raise SystemExit(0 if (3,10) <= sys.version_info[:2] < (3,13) else 1)" >nul 2>&1
  if not errorlevel 1 goto localpython
)
py -3.12 -c "import sys" >nul 2>&1 && (py -3.12 -m venv --system-site-packages .mask_test_env & goto install)
py -3.11 -c "import sys" >nul 2>&1 && (py -3.11 -m venv --system-site-packages .mask_test_env & goto install)
py -3.10 -c "import sys" >nul 2>&1 && (py -3.10 -m venv --system-site-packages .mask_test_env & goto install)
echo ERROR: Python 3.10-3.12 not found. Send a screenshot of this window.
goto failed
:localpython
"%PYEXE%" -m venv --system-site-packages .mask_test_env
:install
if not exist ".mask_test_env\Scripts\python.exe" goto failed
".mask_test_env\Scripts\python.exe" -m pip install "onnxruntime==1.20.1" "numpy>=1.24,<2"
if errorlevel 1 goto failed
".mask_test_env\Scripts\python.exe" -c "import onnxruntime, numpy, cv2, tkinter; print('OK: libraries are ready')"
if errorlevel 1 goto failed
echo.
echo SUCCESS. Now run the test file in this folder.
pause
exit /b 0
:failed
echo.
echo SETUP FAILED. Please send a screenshot of this window.
pause
exit /b 1
