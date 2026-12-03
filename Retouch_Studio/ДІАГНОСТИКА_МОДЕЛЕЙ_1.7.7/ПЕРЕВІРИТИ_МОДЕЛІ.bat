@echo off
setlocal
cd /d "%~dp0"
set "PYEXE=%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
if exist "%PYEXE%" (
  "%PYEXE%" -c "import sys; raise SystemExit(0 if (3,10) <= sys.version_info[:2] < (3,13) else 1)" >nul 2>&1
  if not errorlevel 1 goto localpython
)
py -3.12 -c "import sys" >nul 2>&1 && (py -3.12 check_models.py & goto done)
py -3.11 -c "import sys" >nul 2>&1 && (py -3.11 check_models.py & goto done)
py -3.10 -c "import sys" >nul 2>&1 && (py -3.10 check_models.py & goto done)
echo Python 3.10-3.12 was not found. Please send a screenshot of this window.
goto done
:localpython
"%PYEXE%" check_models.py
:done
echo.
echo Send model_diagnostic_1.7.7.txt from this folder to the developer.
echo If the file was not created, send a screenshot of this window.
pause
