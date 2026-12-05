@echo off
rem TabulationApp.bat — one-shot launcher for Windows.
rem Bootstraps the venv if missing, applies migrations + collectstatic, then
rem serves via daphne (ASGI — required for the live WebSocket board) on :8080.
rem For unattended boot use NSSM instead (see RUNBOOK.md). Close this window to stop.
setlocal EnableExtensions
cd /d "%~dp0"
title Tabulation App
set "PORT=8080"
set "PY=.venv\Scripts\python.exe"

rem --- 1. Python / venv bootstrap -------------------------------------------
if exist "%PY%" goto :portcheck
echo == First run: creating virtualenv ==
where py >nul 2>nul
if errorlevel 1 (set "BOOT=python") else (set "BOOT=py -3")
%BOOT% --version >nul 2>nul
if errorlevel 1 (
    echo ERROR: Python not found. Install Python 3.10+ from python.org and re-run.
    pause
    exit /b 1
)
%BOOT% -m venv .venv || goto :fail
"%PY%" -m pip install --upgrade pip
"%PY%" -m pip install -r requirements.txt || goto :fail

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

rem --- 3. Database + static files (idempotent) --------------------------------
echo == Applying migrations ==
"%PY%" manage.py migrate --noinput || goto :fail
echo == Collecting static files ==
"%PY%" manage.py collectstatic --noinput >nul || goto :fail

rem --- 4. Launch ----------------------------------------------------------------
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
