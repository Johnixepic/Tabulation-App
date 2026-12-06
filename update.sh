#!/usr/bin/env bash
# update.sh — update an existing install to the latest code (Linux).
#
#   git pull  ->  deps + .env/migrations/staticfiles via setup.sh  ->  service restart
#
# Idempotent and safe: if there is nothing new it just re-applies the current
# state. Refuses to clobber local edits — `git pull --ff-only` fails loudly and
# stops before anything is changed.
set -euo pipefail
cd "$(dirname "$0")"

# --- 1. Must be a git checkout --------------------------------------------------
if ! git rev-parse --git-dir >/dev/null 2>&1; then
  echo "ERROR: this folder is not a git repository — update.sh only works on a clone."
  echo "       (Fresh install? Just run setup.sh, then TabulationApp.sh.)"
  exit 1
fi

# --- 2. Pull latest code -----------------------------------------------------------
echo "== Checking for updates =="
read_version() { [[ -f VERSION ]] && tr -d '[:space:]' < VERSION || echo unknown; }
VER_BEFORE="$(read_version)"
BEFORE="$(git rev-parse HEAD)"
if ! git pull --ff-only; then
  echo
  echo "ERROR: could not fast-forward. Common causes:"
  echo "  - local edits to tracked files (commit or stash them, then re-run)"
  echo "  - the clone has diverged from origin/master"
  exit 1
fi
AFTER="$(git rev-parse HEAD)"
VER_AFTER="$(read_version)"
if [[ "$BEFORE" == "$AFTER" ]]; then
  echo "== Already up to date (v$VER_AFTER) =="
else
  echo "== Pulled new commits: =="
  git log --oneline "$BEFORE".."$AFTER" | sed 's/^/   /'
  if [[ "$VER_BEFORE" != "$VER_AFTER" ]]; then
    echo "   Version: v$VER_BEFORE -> v$VER_AFTER"
  fi
fi

# --- 3. Apply: deps, migrations, static files, admin account ----------------------
TABULATION_SETUP_QUIET=1 bash setup.sh

# --- 4. Restart the service, if one is installed -----------------------------------
UNIT="tabulation-app"
if command -v systemctl >/dev/null 2>&1 && systemctl list-unit-files "${UNIT}.service" --no-legend 2>/dev/null | grep -q .; then
  if sudo -n systemctl restart "$UNIT"; then
    echo "== Restarted $UNIT.service =="
  else
    echo "NOTE: $UNIT.service is installed but needs root to restart."
    echo "      Run:  sudo systemctl restart $UNIT"
  fi
else
  echo "NOTE: no systemd service found — if the app is running via TabulationApp.sh,"
  echo "      stop it (Ctrl+C) and start it again to pick up the update."
fi

echo
echo "Update complete."