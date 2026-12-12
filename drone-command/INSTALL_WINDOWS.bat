@echo off
setlocal
cd /d "%~dp0"
title Drone Command - Install
 echo.
 echo === Drone Command 2D installer ===
 echo This installs the browser game for the current Windows user.
 echo It does NOT install Python. Solo play does not require Python.
 echo.
if not exist "%~dp0index.html" goto missing
if not exist "%~dp0game.js" goto missing
if not exist "%~dp0assets\terrain-donetsk.png" goto missing
if not defined LOCALAPPDATA goto nodestination
set "DRONE_INSTALL=%LOCALAPPDATA%\DroneCommand"
if /i "%~dp0"=="%DRONE_INSTALL%\" goto shortcuts
if not exist "%DRONE_INSTALL%" mkdir "%DRONE_INSTALL%"
if not exist "%DRONE_INSTALL%" goto copyerror
echo Copying files to "%DRONE_INSTALL%" ...
robocopy "%~dp0." "%DRONE_INSTALL%" /E /XD __pycache__ /R:1 /W:1 /NFL /NDL /NJH /NJS /NP >nul
if errorlevel 8 goto copyerror
if not exist "%DRONE_INSTALL%\index.html" goto copyerror
:shortcuts
echo Creating desktop shortcuts...
powershell.exe -NoProfile -ExecutionPolicy Bypass -Command "$ErrorActionPreference='Stop'; $d=[Environment]::GetFolderPath('Desktop'); if (-not $d -or -not (Test-Path -LiteralPath $d)) { throw 'Desktop folder not found' }; $w=New-Object -ComObject WScript.Shell; foreach($p in @(@('Drone Command 2D','START_SOLO.bat'),@('Drone Command LAN','START_LAN.bat'))) { $s=$w.CreateShortcut((Join-Path $d ($p[0]+'.lnk'))); $s.TargetPath=Join-Path $env:DRONE_INSTALL $p[1]; $s.WorkingDirectory=$env:DRONE_INSTALL; $s.Save() }"
if errorlevel 1 goto shortcuterror
echo.
echo Installed successfully in: "%DRONE_INSTALL%"
echo Open "Drone Command 2D" on the desktop to play solo.
echo For LAN use "Drone Command LAN". LAN requires Python 3.8 or newer.
echo The installer did not modify the firewall or system Python.
pause
exit /b 0
:shortcuterror
echo.
echo Files were copied, but desktop shortcuts could not be created.
echo Open this folder and run START_SOLO.bat manually:
echo "%DRONE_INSTALL%"
pause
exit /b 1
:missing
echo ERROR: Game files not found. Extract the WHOLE ZIP first,
echo then run INSTALL_WINDOWS.bat from the extracted drone-command folder.
pause
exit /b 1
:nodestination
echo ERROR: LOCALAPPDATA is not set. Cannot choose an installation folder.
pause
exit /b 1
:copyerror
echo ERROR: Copy failed. Check free space and permissions in:
echo "%DRONE_INSTALL%"
pause
exit /b 1
