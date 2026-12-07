@echo off
rem Self-elevating wrapper for firewall.ps1 (LAN helper for the Tabulation App).
rem Double-click this file: if not elevated it re-launches itself as
rem Administrator, then runs the script with whatever mode you passed
rem (setup / close / status; default is status).
setlocal
set "PS=%~dp0firewall.ps1"

rem fltmc only exists on Windows and fails for non-admins — cheap admin probe.
fltmc >nul 2>&1
if %errorlevel%==0 goto :run

echo Requesting administrator rights...
powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -ArgumentList %* -Verb RunAs"
exit /b

:run
rem Already elevated (or user declined UAC): run the script here.
if "%~1"=="" (
    powershell -NoProfile -ExecutionPolicy Bypass -File "%PS%" status
) else (
    powershell -NoProfile -ExecutionPolicy Bypass -File "%PS%" %*
)
echo.
pause