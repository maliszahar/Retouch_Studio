@echo off
setlocal
title Retouch Studio - one-time setup (autostart + button)

echo === Retouch Studio: ONE-TIME setup ===
echo This script does two things:
echo   1) Makes the ENGINE start automatically at every Windows login (minimized)
echo      - after this you NEVER need to open the folder to start it again;
echo   2) Registers the retouchstudio protocol for the plugin button.
echo Running it a second time is harmless but not needed.
echo.

set "HERE=%~dp0"
if exist "%HERE%START_LOCAL_ENGINE.bat" (
  set "ENGINE_BAT=%HERE%START_LOCAL_ENGINE.bat"
  goto have
)
if exist "%HERE%local_engine\START_LOCAL_ENGINE.bat" (
  set "ENGINE_BAT=%HERE%local_engine\START_LOCAL_ENGINE.bat"
  goto have
)
echo START_LOCAL_ENGINE.bat not found next to this file.
echo Type the FULL path to START_LOCAL_ENGINE.bat and press Enter:
set /p ENGINE_BAT=Path:
set "ENGINE_BAT=%ENGINE_BAT:"=%"
if not exist "%ENGINE_BAT%" (
  echo File not found: %ENGINE_BAT%
  pause
  exit /b 1
)
:have
:: --- SANITY CHECK: the bat must NOT run from a ZIP archive / temp folder.
::     Windows silently extracts a double-clicked .bat to %TEMP% and runs it
::     there - the registered autostart path then dies when temp is cleaned. ---
if exist "%HERE%local_engine\server.py" goto path_ok
if /i not "%TEMP%" == "" (
  echo %HERE% | findstr /i "%TEMP%" >nul && (
    echo PROBLEM: you ran this file from inside a ZIP archive ^(temporary folder^).
    echo The autostart would point to a folder that Windows deletes.
    echo.
    echo HOW TO FIX: extract the whole ZIP to a permanent folder first
    echo ^(right click on ZIP - Extract all^), then run this .bat from there.
    pause
    exit /b 1
  )
)
:path_ok
echo Checking the folder... OK ^(server.py found^).

:: --- Registry via .reg import: reg.exe /d quoting breaks on some Windows
::     builds with "Invalid syntax", so we import a generated .reg file.
::     IMPORTANT: in "start" the FIRST quoted argument is the WINDOW TITLE,
::     not the command - without an explicit title ("RS Engine") Windows ran
::     an empty console instead of the bat (autostart silently did nothing). ---
set "ESCP=%ENGINE_BAT:\=\\%"
> "%TEMP%\retouchstudio.reg" echo Windows Registry Editor Version 5.00
>>"%TEMP%\retouchstudio.reg" echo.
>>"%TEMP%\retouchstudio.reg" echo [HKEY_CURRENT_USER\Software\Microsoft\Windows\CurrentVersion\Run]
>>"%TEMP%\retouchstudio.reg" echo "RetouchStudioEngine"="cmd /c start \"RS Engine\" /min \"%ESCP%\""
>>"%TEMP%\retouchstudio.reg" echo.
>>"%TEMP%\retouchstudio.reg" echo [HKEY_CURRENT_USER\Software\Classes\retouchstudio]
>>"%TEMP%\retouchstudio.reg" echo @="URL:RetouchStudio Launcher"
>>"%TEMP%\retouchstudio.reg" echo "URL Protocol"=""
>>"%TEMP%\retouchstudio.reg" echo.
>>"%TEMP%\retouchstudio.reg" echo [HKEY_CURRENT_USER\Software\Classes\retouchstudio\shell\open\command]
>>"%TEMP%\retouchstudio.reg" echo @="\"%ESCP%\" \"%%1\""
reg import "%TEMP%\retouchstudio.reg" >nul 2>&1
if errorlevel 1 (
  echo Registry import failed. Temp file content:
  type "%TEMP%\retouchstudio.reg"
  echo.
  echo Send this text to the developer.
  pause
  exit /b 1
)
del "%TEMP%\retouchstudio.reg" >nul 2>&1
echo --- Verify autostart entry (must show the path to START_LOCAL_ENGINE.bat): ---
reg query "HKCU\Software\Microsoft\Windows\CurrentVersion\Run" /v RetouchStudioEngine

echo.
echo DONE.
echo   - The engine now starts AUTOMATICALLY at every Windows login (minimized).
echo   - Registered path: %ENGINE_BAT%
echo   - Start it once manually now: START_LOCAL_ENGINE.bat (or just reboot).
echo   - In Photoshop the yellow "Waiting for server..." pill turns green
echo     within ~10 seconds of the engine starting.
echo   - To UNDO the autostart:
echo       reg delete "HKCU\Software\Microsoft\Windows\CurrentVersion\Run" /v RetouchStudioEngine /f
echo.
pause
