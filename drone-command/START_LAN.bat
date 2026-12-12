@echo off
setlocal
cd /d "%~dp0"
title Drone Command - LAN server
if not exist "%~dp0server.py" goto missing
rem First try the official Windows Python launcher, if a usable version exists.
where py >nul 2>&1
if errorlevel 1 goto findpython
py -3 -c "import sys; sys.exit(sys.version_info < (3,8))" >nul 2>&1
if not errorlevel 1 goto usepy
:findpython
set "PYTHON_EXE="
rem Skip Windows Store aliases, which are not a Python installation.
for /f "delims=" %%P in ('where python 2^>nul') do call :tryPython "%%P"
if defined PYTHON_EXE goto usepython
goto nopython
:tryPython
if defined PYTHON_EXE exit /b 0
if /i "%~dp1"=="%LOCALAPPDATA%\Microsoft\WindowsApps\" exit /b 0
"%~1" -c "import sys; sys.exit(sys.version_info < (3,8))" >nul 2>&1
if errorlevel 1 exit /b 0
set "PYTHON_EXE=%~1"
exit /b 0
:usepy
echo Starting Drone Command LAN server on port 8000.
echo On this PC open http://localhost:8000 in your browser.
echo Other players use this PC's local IP address and port 8000.
echo Keep this window open while playing. Ctrl+C stops the server.
py -3 "%~dp0server.py"
goto stopped
:usepython
echo Starting Drone Command LAN server on port 8000.
echo On this PC open http://localhost:8000 in your browser.
echo Other players use this PC's local IP address and port 8000.
echo Keep this window open while playing. Ctrl+C stops the server.
"%PYTHON_EXE%" "%~dp0server.py"
:stopped
echo.
echo Server stopped or failed to start. If port 8000 is busy, close the other server.
pause
exit /b 1
:nopython
echo.
echo No working Python 3.8 or newer was found. LAN needs Python.
echo Install Python from https://www.python.org/downloads/windows/
echo During installation enable "Add Python to PATH", then run this file again.
echo For solo play, use START_SOLO.bat instead. It does not need Python.
pause
exit /b 1
:missing
echo ERROR: server.py is missing. Extract the entire ZIP first.
pause
exit /b 1
