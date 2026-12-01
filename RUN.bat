@echo off
setlocal
cd /d "%~dp0"
if not defined GGF_K6_HOME set "GGF_K6_HOME=%CD%"
if not exist "%GGF_K6_HOME%\active.txt" goto manual
set /p "REV="<"%GGF_K6_HOME%\active.txt"
set "GGF_K6_DATA=%GGF_K6_HOME%\Scene-Takes"
set "SCRIPT=%GGF_K6_HOME%\versions\%REV%\Scene-Takes\app.py"
"%GGF_K6_HOME%\Scene-Takes\.venv\Scripts\python.exe" -u "%SCRIPT%" %*
if errorlevel 1 pause
exit /b
:manual
Scene-Takes\.venv\Scripts\python.exe -u Scene-Takes\app.py %*
if errorlevel 1 pause
