@echo off
setlocal
cd /d "%~dp0"
echo Retouch Studio SAM-pose2seg 1.8.7 - local checkpoint fix
if not exist ".sam_env\Scripts\python.exe" (
 echo ERROR: Copy this BAT and test_sam_187.py into your existing TEST_SAM_POSE_1.8.6 folder.
 echo They must be next to the original BAT files and .sam_env folder.
 pause
 exit /b 1
)
if not exist "setup_model.py" (
 echo ERROR: setup_model.py missing. Copy both files into the 1.8.6 folder.
 pause
 exit /b 1
)
if not exist "test_sam_187.py" (
 echo ERROR: test_sam_187.py missing. Copy both files into the 1.8.6 folder.
 pause
 exit /b 1
)
echo Checking installed model. No new model or libraries will be downloaded.
".sam_env\Scripts\python.exe" -u test_sam_187.py --check
if errorlevel 1 goto failed
".sam_env\Scripts\python.exe" -u test_sam_187.py
if errorlevel 1 goto failed
echo Test ended.
pause
exit /b 0
:failed
echo TEST FAILED. Please send result.txt or a screenshot of this window.
pause
exit /b 1
