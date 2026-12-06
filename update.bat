@echo off
rem update.bat - update an existing install to the latest code (Windows).
rem git pull -> setup.bat (deps/migrations/statics/admin) -> service restart.
rem Safe to re-run: if there is nothing new it just re-applies current state.
setlocal EnableExtensions
cd /d "%~dp0"
title Tabulation App - Update

where git >nul 2>nul
if errorlevel 1 goto :no_git
git rev-parse --git-dir >nul 2>nul
if errorlevel 1 goto :no_git

echo == Checking for updates ==
set "VER_BEFORE=unknown"
if exist VERSION set /p VER_BEFORE=<VERSION
for /f "delims=" %%a in ('git rev-parse HEAD') do set "BEFORE=%%a"
git pull --ff-only
if errorlevel 1 goto :pull_fail
for /f "delims=" %%a in ('git rev-parse HEAD') do set "AFTER=%%a"
set "VER_AFTER=unknown"
if exist VERSION set /p VER_AFTER=<VERSION
if "%BEFORE%"=="%AFTER%" (
    echo == Already up to date ^(v%VER_AFTER%^) ==
) else (
    echo == Pulled new commits: ==
    for /f "delims=" %%l in ('git log --oneline %BEFORE%..%AFTER%') do echo    %%l
    if not "%VER_BEFORE%"=="%VER_AFTER%" echo    Version: v%VER_BEFORE% -^> v%VER_AFTER%
)

set "TABULATION_SETUP_QUIET=1"
call setup.bat || goto :fail

rem --- Restart the service, if one is installed ---------------------------------
sc query TabulationApp >nul 2>nul
if errorlevel 1 goto :launcher_note
echo.
echo == Service 'TabulationApp' detected ==
where nssm >nul 2>nul
if errorlevel 1 goto :svc_hint
nssm restart TabulationApp >nul 2>nul
if errorlevel 1 goto :svc_hint
echo    Restarted service 'TabulationApp' via nssm.
goto :done

:svc_hint
echo    Restart it from an administrator prompt:  nssm restart TabulationApp
goto :done

:launcher_note
echo NOTE: no Windows service found - if the app is running via TabulationApp.bat,
echo       close that window and start it again to pick up the update.
goto :done

:no_git
echo ERROR: git not found, or this folder is not a git repository.
echo        update.bat only works on a git clone of the project.
echo        (Fresh install? Just run setup.bat, then TabulationApp.bat.)
pause
exit /b 1

:pull_fail
echo.
echo ERROR: could not fast-forward. Common causes:
echo   - local edits to tracked files (commit or stash them, then re-run)
echo   - the clone has diverged from origin/master
pause
exit /b 1

:fail
echo.
echo == Update failed during setup - see the message above. ==
pause
exit /b 1

:done
endlocal
exit /b 0