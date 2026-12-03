@echo off
setlocal
cd /d "%~dp0"
echo Retouch Studio 1.9.1 - click-by-click edge test (CPU)
if not exist ".rf_sam_env\Scripts\python.exe" (
 echo Copy this BAT and magnetic_191.py into the EXISTING 1.8.8 test folder.
 echo They must be next to inference.py, models.py and 2_TEST_RF_SAM2.bat.
 pause
 exit /b 1
)
if not exist "inference.py" goto missing
if not exist "models.py" goto missing
if not exist "test_models.py" goto missing
if not exist "magnetic_191.py" goto missing
".rf_sam_env\Scripts\python.exe" -u magnetic_191.py
if errorlevel 1 goto failed
echo Test ended.
pause
exit /b 0
:missing
echo Required files missing. Copy BOTH new files into the EXISTING 1.8.8 folder.
pause
exit /b 1
:failed
echo TEST FAILED. Send result.txt or a screenshot of this window.
pause
exit /b 1
