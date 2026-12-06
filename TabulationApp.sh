#!/usr/bin/env bash
# TabulationApp.sh — one-shot launcher for Linux (and macOS dev).
# Bootstraps the venv if missing, ensures the LAN firewall allows :8080,
# applies migrations + collectstatic, then serves via daphne (ASGI — required
# for the live WebSocket board) on :8080.
# For unattended boot use systemd instead (see RUNBOOK.md). Stop with Ctrl+C.
set -euo pipefail
cd "$(dirname "$0")"

PORT=8080
PY=".venv/bin/python"

# --- 1. Python / venv bootstrap -------------------------------------------
if [[ ! -x "$PY" ]]; then
  echo "== First run: creating virtualenv =="
  command -v python3 >/dev/null || { echo "ERROR: python3 not found (need 3.10+)"; exit 1; }
  python3 -m venv .venv
  "$PY" -m pip install --upgrade pip >/dev/null
  "$PY" -m pip install -r requirements.txt
fi

# --- 2. Port guard ----------------------------------------------------------
if ss -ltn 2>/dev/null | grep -q ":$PORT " || netstat -ltn 2>/dev/null | grep -q ":$PORT "; then
  echo "ERROR: something is already listening on port $PORT."
  echo "The app may already be running — or a stale process owns the port."
  echo "Check with:  ss -ltnp | grep :$PORT"
  exit 1
fi

# --- 3. Firewall — make :$PORT reachable for judges on the LAN ----------------
# Best-effort and never blocks startup. After the one-time
#   sudo bash scripts/setup-firewall-access.sh
# this runs passwordless via /usr/local/bin/tabulation-firewall; without it we
# print the fix hint instead of prompting (prompts break unattended boots).
if [[ -f scripts/firewall.sh ]]; then
  FW_STATE="$(bash scripts/firewall.sh check 2>/dev/null || echo needs-root)"
  if [[ $FW_STATE == "nofirewall" || $FW_STATE == "inactive" ]]; then
    : # no active ufw firewall — nothing to manage, stay quiet
  elif sudo -n tabulation-firewall setup; then
    : # one-line confirmation already printed by the script
  else
    echo "NOTE: couldn't verify/adjust the firewall (needs root, one-time setup not done?)."
    echo "      If judges can't reach this machine, run:"
    echo "        sudo bash scripts/setup-firewall-access.sh   # one-time passwordless setup"
    echo "      then re-run this launcher (or: sudo bash scripts/firewall.sh setup)."
  fi
fi

# --- 4. Database + static files (idempotent) --------------------------------
echo "== Applying migrations =="
"$PY" manage.py migrate --noinput
echo "== Collecting static files =="
"$PY" manage.py collectstatic --noinput >/dev/null

# --- 5. Launch ----------------------------------------------------------------
LAN_IP="$(hostname -I 2>/dev/null | awk '{print $1}' || true)"
if [[ -z "$LAN_IP" ]]; then
  # Fallback for hosts where `hostname -I` is unavailable (busybox etc.).
  LAN_IP="$(ip -4 route get 1.1.1.1 2>/dev/null | awk '{for(i=1;i<=NF;i++) if($i=="src") print $(i+1)}' || true)"
fi
echo
echo "=============================================================="
echo " Tabulation App is starting on port $PORT"
echo "   Local:    http://127.0.0.1:$PORT/"
if [[ -n "$LAN_IP" ]]; then
  echo "   LAN:      http://$LAN_IP:$PORT/  <- judges connect here"
fi
echo " Stop with Ctrl+C"
echo "=============================================================="
echo

# Best-effort browser open (harmless on headless servers).
if command -v xdg-open >/dev/null 2>&1; then
  ( sleep 2 && xdg-open "http://127.0.0.1:$PORT/" >/dev/null 2>&1 ) &
fi

exec "$PY" -m daphne -b 0.0.0.0 -p "$PORT" config.asgi:application
