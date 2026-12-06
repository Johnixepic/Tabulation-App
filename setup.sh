#!/usr/bin/env bash
# setup.sh — one-shot, idempotent installer for Linux (and macOS dev).
#
# Safe to run any time: creates what's missing, leaves what's already set up
# untouched. Does NOT start the server — run TabulationApp.sh (or the systemd
# service) afterwards. For pulling new releases use update.sh.
#
# What it does (each step skipped if already done):
#   1. Python venv + dependencies (.venv)
#   2. .env with a fresh random secret key and DEBUG=0 (LAN appliance default)
#   3. Database migrations + collectstatic
#   4. An admin superuser account (if none exists yet — password shown once
#      and also saved in the gitignored .env; change it at /admin/)
set -euo pipefail
cd "$(dirname "$0")"

PY=".venv/bin/python"

# --- 1. Python venv + dependencies -------------------------------------------
if [[ ! -x "$PY" ]]; then
  echo "== Creating virtualenv =="
  command -v python3 >/dev/null || { echo "ERROR: python3 not found (need 3.10+)"; exit 1; }
  python3 --version | grep -Eq 'Python 3\.(1[0-9]|[2-9][0-9])' \
    || { echo "ERROR: need Python 3.10+ — found $(python3 --version 2>&1)"; exit 1; }
  python3 -m venv .venv
else
  echo "== Virtualenv already present =="
fi

# Some venvs (uv-built, distro-stripped) ship without pip — bootstrap it.
if ! "$PY" -m pip --version >/dev/null 2>&1; then
  echo "== Bootstrapping pip into virtualenv =="
  "$PY" -m ensurepip --upgrade >/dev/null 2>&1 \
    || { echo "ERROR: no pip in venv and ensurepip failed."; \
         echo "       Install with:  $PY -m ensurepip --upgrade"; exit 1; }
fi

# Install deps only when the venv is new or requirements.txt changed (stamp file).
# Keeps re-runs fast and offline-friendly — no index queries when satisfied.
STAMP=".venv/.deps-stamp"
REQ_HASH="$("$PY" -c 'import hashlib; print(hashlib.sha256(open("requirements.txt","rb").read()).hexdigest())')"
if [[ ! -f "$STAMP" || "$(cat "$STAMP" 2>/dev/null)" != "$REQ_HASH" ]]; then
  if [[ -d vendor ]]; then
    # Offline install bundle (scripts/make-bundle.sh): wheels are pre-downloaded.
    echo "== Installing dependencies (offline bundle: vendor/) =="
    "$PY" -m pip install --no-index --find-links vendor -r requirements.txt >/dev/null \
      || { echo "ERROR: offline install failed — see messages above."; exit 1; }
  else
    echo "== Installing dependencies =="
    "$PY" -m pip install --upgrade pip >/dev/null
    "$PY" -m pip install -r requirements.txt >/dev/null
  fi
  echo "$REQ_HASH" > "$STAMP"
else
  echo "== Dependencies up to date =="
fi

# --- 2. .env (only generated once — never overwritten) ------------------------
if [[ ! -f .env ]]; then
  echo "== Generating .env =="
  SECRET="$("$PY" -c 'import secrets; print(secrets.token_urlsafe(50))')"
  cat > .env <<EOF
DJANGO_SECRET_KEY=$SECRET
DJANGO_DEBUG=0
DJANGO_ALLOWED_HOSTS=*
EOF
  echo "   Created .env (random secret key, DEBUG=0). Edit it if needed."
else
  echo "== .env already present — left untouched =="
fi

# --- 3. Database + static files -------------------------------------------------
echo "== Applying migrations =="
"$PY" manage.py migrate --noinput

echo "== Collecting static files =="
"$PY" manage.py collectstatic --noinput >/dev/null

# --- 4. Admin account (only if none exists) --------------------------------------
HAS_ADMIN="$("$PY" manage.py shell -c \
  'from django.contrib.auth import get_user_model; print(get_user_model().objects.filter(is_superuser=True).exists())' \
  2>/dev/null | tail -n1)"
if [[ "$HAS_ADMIN" != "True" ]]; then
  echo "== Creating admin account =="
  ADMIN_PASS="$("$PY" -c 'import secrets; print(secrets.token_urlsafe(6))')"
  DJANGO_SUPERUSER_PASSWORD="$ADMIN_PASS" \
    "$PY" manage.py createsuperuser --noinput \
    --username admin --email admin@localhost >/dev/null
  # Record it in the (gitignored) .env so it can't be lost to a scrolled-away terminal.
  printf 'ADMIN_INITIAL_PASSWORD=%s\n' "$ADMIN_PASS" >> .env
  echo "   Username: admin"
  echo "   Password: $ADMIN_PASS"
  echo "   (also saved in .env as ADMIN_INITIAL_PASSWORD — change it at /admin/)"
else
  echo "== Admin account already exists =="
fi

if [[ "${TABULATION_SETUP_QUIET:-}" != "1" ]]; then
  echo
  echo "Setup complete. Start the server with:  ./TabulationApp.sh"
  echo "(For auto-start on boot see RUNBOOK.md — systemd/NSSM service install.)"
fi