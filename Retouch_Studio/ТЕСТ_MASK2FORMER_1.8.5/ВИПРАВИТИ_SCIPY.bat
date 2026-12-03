@echo off
setlocal
cd /d "%~dp0"
echo Retouch Studio - Mask2Former SciPy fix 1.8.5
if not exist ".mask2_env\Scripts\python.exe" (
 echo ERROR: Copy this BAT into your existing TEST_MASK2FORMER_1.8.4 folder.
 echo It must be next to 2_TEST_MASK2FORMER.bat and the .mask2_env folder.
 pause
 exit /b 1
)
echo Installing missing SciPy into the existing Mask2Former test environment.
echo Internet required. Existing models and photos are not changed.
".mask2_env\Scripts\python.exe" -m pip install "scipy==1.17.1"
if errorlevel 1 goto failed
".mask2_env\Scripts\python.exe" -c "import scipy; from transformers import Mask2FormerConfig; from transformers.models.mask2former.modeling_mask2former import Mask2FormerLoss; Mask2FormerLoss(Mask2FormerConfig(), {}); print('Dependency check OK. SciPy:', scipy.__version__)"
if errorlevel 1 goto failed
echo.
echo SUCCESS. Now run your existing 2_TEST_MASK2FORMER.bat again.
pause
exit /b 0
:failed
echo.
echo FIX FAILED. Please send a screenshot of this window.
pause
exit /b 1
