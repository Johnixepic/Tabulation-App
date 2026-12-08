@echo off
rem TabulationApp.bat — all-in-one launcher for Windows: setup + LAN firewall + serve.
rem Runs setup.bat (idempotent install: venv, deps, .env, migrations, static
rem files, admin account), makes TCP 2105 reachable for judges on the LAN
rem (best-effort: one UAC prompt only when the rule is missing), then serves
rem via daphne (ASGI — required for the live WebSocket board) on :2105.
rem Override with TABULATION_PORT if needed.
rem
rem Modes:  TabulationApp.bat           launch everything, firewall included
rem         TabulationApp.bat status    print whether TCP %PORT% is open to the LAN
rem         TabulationApp.bat close     post-event lockdown — remove every
rem                                      inbound allow rule for the port
rem
rem To update an existing install run update.bat (see RUNBOOK.md).
rem For unattended boot use NSSM instead. Close this window to stop.
setlocal EnableExtensions
cd /d "%~dp0"
title Tabulation App
set "PORT=%TABULATION_PORT%"
if not defined PORT set "PORT=2105"
set "PY=.venv\Scripts\python.exe"
set "FW_PS=%~dp0scripts\windows\firewall.ps1"

set "MODE=%~1"
if /i "%MODE%"=="status" goto :fw_status
if /i "%MODE%"=="close"  goto :fw_close
if not "%MODE%"=="" (
    echo Unknown option: %MODE%
    echo.
    echo Usage:
    echo   TabulationApp.bat           launch the app ^(and open the firewall if needed^)
    echo   TabulationApp.bat status    show whether TCP %PORT% is open to the LAN
    echo   TabulationApp.bat close     remove every inbound allow rule for TCP %PORT%
    exit /b 1
)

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

rem --- 3. Firewall — best-effort, mirrors TabulationApp.sh ---------------------
rem Judges' phones must reach :2105. "status" is a read-only query (no elevation
rem needed); only when the rule is missing do we ask for admin rights once via
rem UAC. Never blocks startup: if it can't be opened we print the fix hint and
rem carry on — http://127.0.0.1:%PORT%/ keeps working either way.
if not exist "%FW_PS%" goto :fw_done
powershell -NoProfile -ExecutionPolicy Bypass -File "%FW_PS%" status 2>nul | findstr /c:"OPEN:" >nul
if not errorlevel 1 (
    echo Firewall: TCP %PORT% is already open to the local subnet.
    goto :fw_done
)

fltmc >nul 2>&1
if errorlevel 1 goto :fw_uac
echo Firewall: TCP %PORT% is CLOSED — opening it for judges on the LAN ^(already elevated^)...
powershell -NoProfile -ExecutionPolicy Bypass -File "%FW_PS%" setup
goto :fw_recheck

:fw_uac
echo Firewall: TCP %PORT% is CLOSED — opening it for judges on the LAN.
echo Approve the Windows security prompt ^(UAC^) that appears...
powershell -NoProfile -Command "try { Start-Process powershell -Verb RunAs -Wait -ArgumentList @('-NoProfile','-ExecutionPolicy','Bypass','-File','%FW_PS%','setup') } catch { exit 1 }" >nul 2>&1

:fw_recheck
rem Re-check in THIS window so the operator sees the result without hunting
rem for a transient elevated console.
powershell -NoProfile -ExecutionPolicy Bypass -File "%FW_PS%" status 2>nul | findstr /c:"OPEN:" >nul
if not errorlevel 1 (
    echo Firewall: TCP %PORT% is now OPEN to the local subnet — judges can connect.
    goto :fw_done
)
echo.
echo NOTE: couldn't open the firewall automatically ^(declined, or it failed^).
echo       If judges on other devices cannot reach this machine, open it from an
echo       elevated PowerShell:
echo         powershell -NoProfile -ExecutionPolicy Bypass -File "%FW_PS%" setup
echo       Launching anyway — http://127.0.0.1:%PORT%/ still works.
echo.

:fw_done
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

rem ============================================================================
rem Standalone firewall helpers (same engine as the startup step above).
rem ============================================================================

:fw_status
rem Read-only check; no elevation needed.
powershell -NoProfile -ExecutionPolicy Bypass -File "%FW_PS%" status
echo.
pause
exit /b 0

:fw_close
rem Post-event lockdown — remove EVERY inbound allow rule for the port.
fltmc >nul 2>&1
if errorlevel 1 goto :close_uac
powershell -NoProfile -ExecutionPolicy Bypass -File "%FW_PS%" close
echo.
pause
exit /b 0

:close_uac
echo Requesting administrator rights...
powershell -NoProfile -Command "try { Start-Process -FilePath '%~f0' -ArgumentList 'close' -Verb RunAs } catch { exit 1 }" >nul 2>&1
if errorlevel 1 (
    echo ERROR: could not start the elevated helper ^(UAC declined?^).
) else (
    echo A new ^(elevated^) window just opened — it will show the result.
)
pause
exit /b 0
