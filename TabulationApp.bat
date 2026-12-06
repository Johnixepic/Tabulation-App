@echo off
rem TabulationApp.bat — one-shot launcher for Windows.
rem Runs setup.bat (idempotent install: venv, deps, .env, migrations, static
rem files, admin account), then serves via daphne (ASGI — required for the
rem live WebSocket board) on :2105. Override with TABULATION_PORT if needed.
rem To update an existing install run
rem update.bat (see RUNBOOK.md). For unattended boot use NSSM instead.
rem Close this window to stop.
setlocal EnableExtensions
cd /d "%~dp0"
title Tabulation App
set "PORT=%TABULATION_PORT%"
if not defined PORT set "PORT=2105"
set "PY=.venv\Scripts\python.exe"

rem --- 1. Setup (idempotent: venv, deps, .env, migrations, statics, admin) ----
rem Delegates to setup.bat so install logic lives in exactly one place.
set "TABULATION_SETUP_QUIET=1"
call setup.bat || exit /b 1

:portcheck
rem --- 2. Port guard ----------------------------------------------------------
netstat -ano -p tcp | findstr ":%PORT% " | findstr /i "LISTENING" >nul
if not errorlevel 1 (
    echo ERROR: something is already listening on port %PORT%.
    echo The app may already be running — or a stale process owns the port.
    echo Check with:  netstat -ano ^| findstr :%PORT%
    pause
    exit /b 1
)

rem --- 3. Launch ----------------------------------------------------------------
for /f "tokens=2 delims=:" %%a in ('ipconfig ^| findstr /i "IPv4"') do for /f "tokens=1" %%b in ("%%a") do set "LAN_IP=%%b"
echo.
echo ==========================================================
echo  Tabulation App is starting on port %PORT%
echo    Local:   http://127.0.0.1:%PORT%/
if defined LAN_IP echo    LAN:     http://%LAN_IP%:%PORT%/  ^<- judges connect here
echo  Close this window (or Ctrl+C) to stop.
echo ==========================================================
echo.

rem Open the browser once daphne is up (best-effort).
start "" /min cmd /c "timeout /t 2 /nobreak >nul & start http://127.0.0.1:%PORT%/"

"%PY%" -m daphne -b 0.0.0.0 -p %PORT% config.asgi:application
if errorlevel 1 goto :fail
pause
exit /b 0

:fail
echo.
echo == Startup failed — see the message above. ==
pause
exit /b 1
