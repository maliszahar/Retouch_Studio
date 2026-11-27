@echo off
setlocal
cd /d "%~dp0"
set PYEXE="%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
if exist %PYEXE% (
  %PYEXE% -c "import sys; raise SystemExit(0 if (3,10) <= sys.version_info[:2] < (3,13) else 1)" >nul 2>&1
  if not errorlevel 1 goto install
)
call :trylauncher 3.12 && goto install
call :trylauncher 3.11 && goto install
call :trylauncher 3.10 && goto install
echo Python 3.10, 3.11, or 3.12 was not found.
echo I checked the supplied Python312 folder and the Python launcher.
echo Send the exact python.exe path if your installation is elsewhere.
pause
exit /b 1
:install
echo Using: %PYEXE%
%PYEXE% -m pip install --user -r requirements.txt
if errorlevel 1 (
  echo Dependency installation failed. Check the internet connection and Python pip setup.
  pause
  exit /b 1
)
echo Dependencies installed. No face model was downloaded or copied.
pause
exit /b 0
:trylauncher
set "PYEXE=py -%~1"
%PYEXE% -c "import sys; raise SystemExit(0 if (3,10) <= sys.version_info[:2] < (3,13) else 1)" >nul 2>&1
if errorlevel 1 exit /b 1
exit /b 0
