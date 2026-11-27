@echo off
setlocal
title Retouch Studio - one-time registration of the Start-engine button
set "HERE=%~dp0"
if exist "%HERE%START_LOCAL_ENGINE.bat" (
  set "BATPATH=%HERE%START_LOCAL_ENGINE.bat"
  goto register
)
echo START_LOCAL_ENGINE.bat not found next to this file.
echo Put this file into the folder with START_LOCAL_ENGINE.bat and run again,
echo or type the full path to START_LOCAL_ENGINE.bat and press Enter:
set /p BATPATH=Path:
set "BATPATH=%BATPATH:"=%"
if not exist "%BATPATH%" (
  echo File not found: %BATPATH%
  pause
  exit /b 1
)
:register
reg add "HKCU\Software\Classes\retouchstudio" /ve /d "URL:RetouchStudio Launcher" /f >nul
reg add "HKCU\Software\Classes\retouchstudio" /v "URL Protocol" /ve /f >nul
reg add "HKCU\Software\Classes\retouchstudio\shell\open\command" /ve /d "\"%BATPATH%\" \"%%1\"" /f >nul
echo.
echo DONE. The "Start engine" button in Retouch Studio now launches:
echo   %BATPATH%
echo If Windows asks "Open RetouchStudio Launcher?" - click Open once.
echo.
pause
