@echo off
setlocal
cd /d "%~dp0"
chcp 65001 >nul
set PYTHONIOENCODING=utf-8
set PYTHONUNBUFFERED=1
set PYTHONDONTWRITEBYTECODE=1
set "PY=..\Retouch_Studio_1.9.3\.lasso_env\Scripts\python.exe"
echo Retouch Studio 2.0.0 - all-people model test
if not exist "%PY%" (
 echo Copy Retouch_Model_Test BESIDE Retouch_Studio_1.9.3, not inside it.
 echo The existing 1.9.3 environment was not found. Send a screenshot.
 pause
 exit /b 1
)
if not exist "compare_200.py" goto missing
if not exist "regions_200.py" goto missing
if not exist "onnx_200.py" goto missing
if not exist "rf_200.py" goto missing
if not exist "dfine_200.py" goto missing
if not exist "mask2_200.py" goto missing
"%PY%" -u compare_200.py
set "RC=%errorlevel%"
if not "%RC%"=="0" echo Test failed. Please send a screenshot of this window.
echo This window may be closed.
pause
exit /b %RC%
:missing
echo Update is incomplete. Copy the WHOLE Retouch_Model_Test folder again.
pause
exit /b 1
