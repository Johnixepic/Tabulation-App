@echo off
rem setup.bat - one-shot, idempotent installer for Windows.
rem Safe to re-run: creates what's missing, leaves existing setup untouched.
rem Does NOT start the server - run TabulationApp.bat afterwards (or install
rem the NSSM service; see RUNBOOK.md). For pulling new releases use update.bat.
setlocal EnableExtensions
cd /d "%~dp0"
title Tabulation App - Setup
set "PY=.venv\Scripts\python.exe"

rem --- 1. Python venv ----------------------------------------------------------
if exist "%PY%" goto :venv_ok
echo == Creating virtualenv ==
where py >nul 2>nul
if errorlevel 1 (set "BOOT=python") else (set "BOOT=py -3")
%BOOT% --version >nul 2>nul
if errorlevel 1 (
    echo ERROR: Python not found. Install Python 3.10+ from python.org and re-run.
    pause
    exit /b 1
)
%BOOT% -m venv .venv || goto :fail
:venv_ok

rem Some venvs ship without pip - bootstrap it if needed.
"%PY%" -m pip --version >nul 2>nul
if not errorlevel 1 goto :pip_ok
echo == Bootstrapping pip into virtualenv ==
"%PY%" -m ensurepip --upgrade >nul 2>nul
"%PY%" -m pip --version >nul 2>nul
if errorlevel 1 (
    echo ERROR: could not set up pip in the virtualenv.
    pause
    exit /b 1
)
:pip_ok

rem --- 2. Dependencies (stamp file skips re-install when unchanged) -------------
set "STAMP=.venv\.deps-stamp"
for /f "delims=" %%h in ('"%PY%" -c "import hashlib;print(hashlib.sha256(open('requirements.txt','rb').read()).hexdigest())"') do set "REQ_HASH=%%h"
set "OLD_HASH="
if exist "%STAMP%" set /p OLD_HASH=<"%STAMP%"
if not "%REQ_HASH%"=="%OLD_HASH%" goto :install_deps
echo == Dependencies up to date ==
goto :deps_done
:install_deps
if exist vendor\ (
    echo == Installing dependencies ^(offline bundle: vendor^) ==
    "%PY%" -m pip install --no-index --find-links vendor -r requirements.txt >nul || goto :fail
) else (
    echo == Installing dependencies ==
    "%PY%" -m pip install --upgrade pip >nul || goto :fail
    "%PY%" -m pip install -r requirements.txt >nul || goto :fail
)
> "%STAMP%" echo %REQ_HASH%
:deps_done

rem --- 3. .env (generated once, never overwritten) -------------------------------
if exist .env goto :env_ok
echo == Generating .env ==
"%PY%" -c "import secrets,pathlib; pathlib.Path('.env').write_text('DJANGO_SECRET_KEY='+secrets.token_urlsafe(50)+'\nDJANGO_DEBUG=0\nDJANGO_ALLOWED_HOSTS=*\n')" || goto :fail
echo    Created .env (random secret key, DEBUG=0). Edit it if needed.
goto :env_done
:env_ok
echo == .env already present - left untouched ==
:env_done

rem --- 4. Migrations + static files ------------------------------------------------
echo == Applying migrations ==
"%PY%" manage.py migrate --noinput || goto :fail
echo == Collecting static files ==
"%PY%" manage.py collectstatic --noinput >nul || goto :fail

rem --- 5. Admin account (only if none exists) ---------------------------------------
set "HAS_ADMIN="
for /f "delims=" %%a in ('"%PY%" manage.py shell -c "from django.contrib.auth import get_user_model; print(get_user_model().objects.filter(is_superuser=True).exists())" 2^>nul') do set "HAS_ADMIN=%%a"
if "%HAS_ADMIN%"=="True" goto :admin_ok
echo == Creating admin account ==
for /f "delims=" %%p in ('"%PY%" -c "import secrets; print(secrets.token_urlsafe(6))"') do set "ADMIN_PASS=%%p"
set "DJANGO_SUPERUSER_PASSWORD=%ADMIN_PASS%"
"%PY%" manage.py createsuperuser --noinput --username admin --email admin@localhost >nul || goto :fail
echo ADMIN_INITIAL_PASSWORD=%ADMIN_PASS%>> .env
echo    Username: admin
echo    Password: %ADMIN_PASS%
echo    (also saved in .env as ADMIN_INITIAL_PASSWORD - change it at /admin/)
goto :admin_done
:admin_ok
echo == Admin account already exists ==
:admin_done

if "%TABULATION_SETUP_QUIET%"=="1" goto :quiet_end
echo.
echo Setup complete. Start the server with:  TabulationApp.bat
echo (For auto-start on boot see RUNBOOK.md - NSSM service install.)
goto :end
:quiet_end
set "TABULATION_SETUP_QUIET="
:end
endlocal
exit /b 0

:fail
echo.
echo == Setup failed - see the message above. ==
pause
exit /b 1