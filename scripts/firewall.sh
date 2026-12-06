#!/usr/bin/env bash
# firewall.sh — Tabulation App LAN firewall helper (Linux; ufw backend).
#
# Manages exactly one thing: inbound TCP 8080 for the tabulation app.
#
#   setup   Make port 8080 reachable (idempotent). No-op if no active firewall.
#           If existing rules for the port don't cover this machine's own IP
#           (e.g. allowed from 192.168.0.0/24 but you're on 192.168.1.x),
#           adds an any-source rule so judges on ANY LAN subnet get in.
#   close   Remove every allow rule for port 8080 — post-event lockdown.
#   status  Firewall state, rules for the port, and whether anything listens.
#   check   Unprivileged probe: nofirewall | inactive | needs-root (for launchers).
#
# Changes need root. For passwordless use from the launcher, run once per server:
#   sudo bash scripts/setup-firewall-access.sh
# (installs /usr/local/bin/tabulation-firewall + a scoped sudoers entry)
#
# Flags: --dry-run   print what would change; touch nothing.
set -euo pipefail

PORT="${TABULATION_PORT:-8080}"
CMD="${1:-status}"
[[ $# -gt 0 ]] && shift
DRY=0
for a in "$@"; do [[ "$a" == "--dry-run" ]] && DRY=1; done

err() { echo "ERROR: $*" >&2; }

need_root() {
  [[ $EUID -eq 0 ]] && return 0
  err "'$CMD' needs root."
  echo "  try:  sudo bash scripts/firewall.sh $CMD"
  echo "  (one-time passwordless setup: sudo bash scripts/setup-firewall-access.sh)"
  exit 1
}

have_ufw() { command -v ufw >/dev/null 2>&1; }

# Unprivileged check of whether ufw is enabled at all (/etc/ufw/ufw.conf is world-readable).
# echoes: yes | no | unknown
ufw_conf_state() {
  local f=/etc/ufw/ufw.conf
  [[ -r $f ]] || { echo unknown; return; }
  if grep -qE '^[[:space:]]*ENABLED[[:space:]]*=[[:space:]]*yes' "$f"; then echo yes
  elif grep -qE '^[[:space:]]*ENABLED[[:space:]]*=[[:space:]]*no' "$f"; then echo no
  else echo unknown; fi
}

# Lines of `ufw status` that mention our port (not 18080/80800 etc.).
port_lines() { ufw status 2>/dev/null | grep -E "(^|[^0-9])${PORT}([^0-9]|$)" || true; }

# Source column of a ufw-status line: last field, ignoring a trailing "(v6)".
rule_source() {
  local line=$1 s
  s=${line##* }
  [[ $s == "(v6)" ]] && s=$(awk '{print $(NF-1)}' <<<"$line")
  echo "$s"
}

ip2int() { local a b c d; IFS=. read -r a b c d <<<"$1"; echo $(( (a<<24)+(b<<16)+(c<<8)+d )); }

# cidr_has CIDR IP -> exit 0 when IP is inside CIDR
cidr_has() {
  local cidr=$1 ip=$2 net bits n m i
  # NOTE: derive after the `local` line — all expansions in one statement
  # happen before any assignment, so ${cidr%%/*} there would see an empty cidr.
  net=${cidr%%/*}; bits=${cidr##*/}
  [[ $bits =~ ^[0-9]+$ ]] || return 1
  [[ $net =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ ]] || return 1
  (( bits >= 0 && bits <= 32 )) || return 1
  n=$(ip2int "$net")
  if (( bits == 0 )); then m=0; else m=$(( (0xFFFFFFFF << (32 - bits)) & 0xFFFFFFFF )); fi
  i=$(ip2int "$ip")
  (( (i & m) == (n & m) ))
}

host_ips() { ip -4 -o addr show scope global 2>/dev/null | awk '{print $4}' | cut -d/ -f1 || true; }

# Does any existing rule for our port cover at least one of this host's IPs?
# echoes: covered:anywhere | covered:<cidr> | not-covered
port_coverage() {
  local line src hip
  while IFS= read -r line; do
    [[ -z $line ]] && continue
    [[ $line == *" on "* ]] && continue   # interface-pinned rule — doesn't cover LAN
    src=$(rule_source "$line")
    if [[ $src == "Anywhere" ]]; then echo "covered:anywhere"; return 0; fi
    if [[ $src == */* ]]; then
      for hip in $(host_ips); do cidr_has "$src" "$hip" && { echo "covered:$src"; return 0; }; done
    fi
  done < <(port_lines)
  echo "not-covered"
}

cmd_setup() {
  if ! have_ufw; then
    echo "OK: no ufw firewall installed — port $PORT is reachable; nothing to do."
    return 0
  fi
  case "$(ufw_conf_state)" in
    no) echo "OK: ufw is INACTIVE — nothing is blocked; port $PORT is reachable."; return 0 ;;
  esac
  need_root
  local head1; head1=$(ufw status 2>/dev/null | head -1 || true)
  [[ $head1 == *inactive* ]] && { echo "OK: ufw is INACTIVE — nothing is blocked; port $PORT is reachable."; return 0; }

  local cov; cov=$(port_coverage)
  case "$cov" in
    covered:anywhere) echo "OK: port $PORT already allowed from anywhere (ufw)."; return 0 ;;
    covered:*)        echo "OK: port $PORT already allowed for this machine ($cov)."; return 0 ;;
  esac

  local existing; existing=$(port_lines | sed 's/[[:space:]]*$//')
  if [[ -n $existing ]]; then
    echo "NOTE: ufw has rule(s) for port $PORT but they don't cover this machine's IP(s):"
    echo "$existing" | sed 's/^/        /'
    host_ips | sed 's/^/      this host: /'
  fi
  if (( DRY )); then
    echo "DRY-RUN: would run: ufw allow $PORT/tcp"
    return 0
  fi
  ufw allow "$PORT/tcp" >/dev/null
  echo "OK: allowed inbound TCP $PORT (ufw). Judges on any LAN subnet can now reach the app."
}

cmd_close() {
  if ! have_ufw; then echo "OK: no ufw installed — nothing to close."; return 0; fi
  case "$(ufw_conf_state)" in
    no) echo "OK: ufw is INACTIVE — nothing is blocked; port $PORT was never exposed via ufw."; return 0 ;;
  esac
  need_root
  # numbered rules for our port, highest number first (deleting shifts numbers down)
  local nums n found=0
  nums=$(ufw status numbered 2>/dev/null | grep -E "(^|[^0-9])${PORT}([^0-9]|$)" \
         | sed -nE 's/^[[:space:]]*\[ *([0-9]+)\].*/\1/p' | sort -rn || true)
  if [[ -z $nums ]]; then
    echo "OK: no ufw rules for port $PORT — nothing to close."
    return 0
  fi
  for n in $nums; do
    if (( DRY )); then echo "DRY-RUN: would run: ufw delete $n"; found=1; continue; fi
    if ufw --force delete "$n" >/dev/null 2>&1; then echo "deleted rule #$n (port $PORT)"; found=1
    else err "could not delete rule #$n"; fi
  done
  if (( found )); then
    echo "OK: port $PORT is now closed by the firewall. Reopen with: bash scripts/firewall.sh setup"
  else
    err "found rules but deleted none — check 'sudo ufw status numbered'."
    exit 1
  fi
}

cmd_status() {
  echo "== Tabulation App firewall status (port $PORT) =="
  if ss -ltn 2>/dev/null | grep -qE "[:.]${PORT}[[:space:]]" || netstat -ltn 2>/dev/null | grep -q ":${PORT} "; then
    echo "listener : something IS listening on :$PORT"
  else
    echo "listener : nothing listening on :$PORT (is daphne running?)"
  fi
  if ! have_ufw; then
    echo "firewall : ufw NOT installed — no OS-level blocking; port $PORT should be reachable."
    return 0
  fi
  case "$(ufw_conf_state)" in
    no) echo "firewall : ufw INSTALLED but INACTIVE — nothing is blocked; port $PORT should be reachable."; return 0 ;;
  esac
  need_root
  local head1; head1=$(ufw status 2>/dev/null | head -1 || true)
  if [[ $head1 == *inactive* ]]; then
    echo "firewall : ufw INACTIVE — nothing is blocked; port $PORT should be reachable."
    return 0
  fi
  echo "firewall : ufw ACTIVE. Rules mentioning port $PORT:"
  local out; out=$(ufw status numbered 2>/dev/null | grep -E "(^|[^0-9])${PORT}([^0-9]|$)" || true)
  if [[ -z $out ]]; then
    echo "        (none — inbound $PORT is BLOCKED by the firewall!)"
    echo "        fix: sudo bash scripts/firewall.sh setup"
    return 0
  fi
  printf '%s\n' "$out" | sed 's/^/        /'
  local cov; cov=$(port_coverage)
  case "$cov" in
    covered:anywhere) echo "        -> covers this machine from anywhere." ;;
    covered:*)        echo "        -> covers this machine ($cov)." ;;
    not-covered)      echo "        WARNING: none of these rules cover this machine's IP(s):"
                      host_ips | sed 's/^/          /'
                      echo "        fix: sudo bash scripts/firewall.sh setup" ;;
  esac
}

cmd_check() {
  # Unprivileged probe used by TabulationApp.sh: is there anything for root to do?
  # stdout: nofirewall | inactive | needs-root   (exit always 0)
  if ! have_ufw; then echo "nofirewall"; return 0; fi
  case "$(ufw_conf_state)" in
    no)  echo "inactive"; return 0 ;;
    yes) echo "needs-root"; return 0 ;;
    *)   # conf unreadable: fall back to ufw's own report (works unprivileged enough)
         local head1; head1=$(ufw status 2>/dev/null | head -1 || true)
         if [[ $head1 == *inactive* ]]; then echo "inactive"; else echo "needs-root"; fi ;;
  esac
}

case "$CMD" in
  setup)  cmd_setup ;;
  close)  cmd_close ;;
  status) cmd_status ;;
  check)  cmd_check ;;
  *) err "unknown command '$CMD' (use: setup | close | status [--dry-run])"; exit 2 ;;
esac
