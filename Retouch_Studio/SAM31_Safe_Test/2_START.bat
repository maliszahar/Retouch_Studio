@echo off
setlocal
if not exist "%~dp0runtime\venv\Scripts\pythonw.exe" (
  echo Run 1_INSTALL.bat first. Use this test's isolated environment only.
  pause
  exit /b 1
)
start "SAM31 Safe Test 1.0.0" "%~dp0runtime\venv\Scripts\pythonw.exe" "%~dp0launch_gui.py"
exit /b 0
