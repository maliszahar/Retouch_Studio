@echo off
setlocal
title Retouch Studio - one-time setup (autostart + button)

echo === Retouch Studio: ONE-TIME setup ===
echo This script does two things:
echo   1) Makes the ENGINE start automatically at every Windows login
echo      HIDDEN - no black window pops up after PC reboot, it just runs
echo      quietly in the background;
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

:: --- HIDDEN AUTOSTART: create a tiny VBS launcher next to the START bat.
::     The Windows autostart entry points to this VBS, which starts the bat
::     in a HIDDEN window (style 0): after PC reboot NO black window pops up.
::     The engine still runs fully; its status is the chip in the plugin
::     panel; the crash journal is engine_log.txt next to server.py. ---
for %%I in ("%ENGINE_BAT%") do set "VBS_PATH=%%~dpIRS_ENGINE_HIDDEN_START.vbs"
> "%VBS_PATH%" echo ' Retouch Studio engine autostart - hidden window (made by REGISTER_START_BUTTON.bat)
>>"%VBS_PATH%" echo ' Do NOT delete this file: the Windows autostart points to it.
>>"%VBS_PATH%" echo CreateObject("WScript.Shell").Run """%ENGINE_BAT%""", 0, False

:: --- Registry via .reg import: reg.exe /d quoting breaks on some Windows
::     builds with "Invalid syntax", so we import a generated .reg file.
::     IMPORTANT: in "start" the FIRST quoted argument is the WINDOW TITLE,
::     not the command - without an explicit title ("RS Engine") Windows ran
::     an empty console instead of the bat (autostart silently did nothing). ---
set "ESCP=%VBS_PATH:\=\\%"
> "%TEMP%\retouchstudio.reg" echo Windows Registry Editor Version 5.00
>>"%TEMP%\retouchstudio.reg" echo.
>>"%TEMP%\retouchstudio.reg" echo [HKEY_CURRENT_USER\Software\Microsoft\Windows\CurrentVersion\Run]
>>"%TEMP%\retouchstudio.reg" echo "RetouchStudioEngine"="wscript.exe \"%ESCP%\""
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
echo --- Verify autostart entry (must show RS_ENGINE_HIDDEN_START.vbs): ---
reg query "HKCU\Software\Microsoft\Windows\CurrentVersion\Run" /v RetouchStudioEngine

echo.
echo DONE.
echo   - The engine now starts AUTOMATICALLY at every Windows login, HIDDEN
echo     (no black window - it just runs in the background).
echo   - Registered path: %VBS_PATH%
echo   - To STOP the engine: double-click STOP_LOCAL_ENGINE.bat.
echo   - To start it by hand with a visible window: START_LOCAL_ENGINE.bat
echo     (the visible window is also the engine - minimize, do not close).
echo   - In Photoshop the yellow chip turns green within ~10 seconds.
echo   - Crash journal: engine_log.txt in the local_engine folder.
echo   - To UNDO the autostart:
echo       reg delete "HKCU\Software\Microsoft\Windows\CurrentVersion\Run" /v RetouchStudioEngine /f
echo.
pause
