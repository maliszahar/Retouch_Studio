@echo off
setlocal DisableDelayedExpansion
rem Retouch Studio 2.0.33: use the same safe launcher as the update ZIP.
call "%~dp0local_engine\START_LOCAL_ENGINE.bat" %*
exit /b %errorlevel%
