@echo off
setlocal DisableDelayedExpansion
rem Retouch Studio 2.0.34: use the same safe launcher as the update ZIP.
call "%~dp0local_engine\REGISTER_START_BUTTON.bat" %*
exit /b %errorlevel%
