#!/usr/bin/env bash
# setup-firewall-access.sh — ONE-TIME root setup so TabulationApp.sh can manage
# the firewall without prompting for a password at event time.
#
# Run once per server:   sudo bash scripts/setup-firewall-access.sh
#
# What it does:
#   1. Installs /usr/local/bin/tabulation-firewall (wrapper around scripts/firewall.sh)
#   2. Adds /etc/sudoers.d/90-tabulation-firewall granting the invoking user
#      NOPASSWD for exactly: setup | close | status (with optional --dry-run)
#
# Nothing else is granted. Remove anytime:
#   sudo rm /etc/sudoers.d/90-tabulation-firewall /usr/local/bin/tabulation-firewall
set -euo pipefail

cd "$(dirname "$0")"
REPO_FIREWALL="$(pwd)/firewall.sh"
[[ -f $REPO_FIREWALL ]] || { echo "ERROR: scripts/firewall.sh not found next to this script." >&2; exit 1; }

TARGET_USER="${SUDO_USER:-}"
if [[ -z $TARGET_USER || $TARGET_USER == root ]]; then
  echo "ERROR: run with sudo so the grant targets your normal user:" >&2
  echo "       sudo bash scripts/setup-firewall-access.sh" >&2
  exit 1
fi

# --- 1. wrapper in /usr/local/bin -------------------------------------------
WRAPPER=/usr/local/bin/tabulation-firewall
cat > "$WRAPPER" <<EOF
#!/usr/bin/env bash
# Installed by scripts/setup-firewall-access.sh — do not edit; the logic lives
# in the repo so updates flow through: $REPO_FIREWALL
exec /bin/bash "$REPO_FIREWALL" "\$@"
EOF
chmod 755 "$WRAPPER"
echo "installed: $WRAPPER -> $REPO_FIREWALL"

# --- 2. scoped sudoers drop-in ------------------------------------------------
SUDOERS=/etc/sudoers.d/90-tabulation-firewall
cat > "$SUDOERS" <<EOF
# Tabulation App firewall helper — one-time setup via scripts/setup-firewall-access.sh
$TARGET_USER ALL=(root) NOPASSWD: \\
    $WRAPPER setup, $WRAPPER setup --dry-run, \\
    $WRAPPER close, $WRAPPER close --dry-run, \\
    $WRAPPER status, $WRAPPER status --dry-run
EOF
chmod 440 "$SUDOERS"

# --- 3. validate before trusting it -------------------------------------------
if visudo -cf "$SUDOERS" >/dev/null 2>&1; then
  echo "ok: sudoers validated ($TARGET_USER may run '$WRAPPER {setup,close,status}' without password)"
else
  rm -f "$SUDOERS"
  echo "ERROR: sudoers validation FAILED — removed the drop-in; nothing changed." >&2
  exit 1
fi

echo
echo "Done. TabulationApp.sh will now open port ${TABULATION_PORT:-2105} automatically on startup"
echo "(scoped to this machine's LAN subnet(s); override: TABULATION_FIREWALL_CIDR=<net/bits>)."
echo "Post-event lockdown:  bash scripts/firewall.sh close"
