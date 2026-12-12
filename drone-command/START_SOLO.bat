@echo off
setlocal
cd /d "%~dp0"
if not exist "%~dp0index.html" goto missing
echo Opening Drone Command 2D in your browser. Python is not needed for solo play.
start "" "%~dp0index.html"
if errorlevel 1 goto failed
exit /b 0
:missing
echo ERROR: index.html is missing. Extract the entire ZIP first.
pause
exit /b 1
:failed
echo Could not open a browser. Open index.html manually in a browser.
pause
exit /b 1
