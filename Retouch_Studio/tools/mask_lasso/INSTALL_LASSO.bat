@echo off
setlocal
set PYTHONIOENCODING=utf-8
cd /d "%~dp0"
set PYEXE="%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
if exist %PYEXE% (
  %PYEXE% -c "import sys; raise SystemExit(0 if (3,10) <= sys.version_info[:2] < (3,13) else 1)" >nul 2>&1
  if not errorlevel 1 goto run
)
call :trylauncher 3.12 && goto run
call :trylauncher 3.11 && goto run
call :trylauncher 3.10 && goto run
echo Python 3.10, 3.11 or 3.12 was not found.
pause
exit /b 1
:run
echo Using: %PYEXE%
%PYEXE% -m pip install --user -r requirements_lasso.txt
if errorlevel 1 (echo Install failed. & pause & exit /b 1)
echo Done. Now run SELFTEST_LASSO.bat, then START_MASK_LASSO.bat
pause
exit /b 0
:trylauncher
set "PYEXE=py -%~1"
%PYEXE% -c "import sys; raise SystemExit(0 if (3,10) <= sys.version_info[:2] < (3,13) else 1)" >nul 2>&1
if errorlevel 1 exit /b 1
exit /b 0
