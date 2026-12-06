#!/usr/bin/env bash
# firewall.sh — Tabulation App LAN firewall helper (Linux; ufw backend).
#
# Manages exactly one thing: inbound TCP 2105 for the tabulation app.
#
#   setup   Make port 2105 reachable (idempotent, tight). No-op if no active
#           firewall or an existing rule already covers this machine's IP.
#           Otherwise: deletes stale rules for the port that don't cover this
#           machine (e.g. allowed from 192.168.0.0/24 while you're on
#           192.168.1.x) and allows the port from THIS host's LAN subnet(s)
#           only — computed from the live interfaces, so moving networks
#           self-heals at every launcher start. Override with
#           TABULATION_FIREWALL_CIDR=<net/bits> (e.g. 10.0.0.0/8 for
#           multi-subnet venues or Tailscale/VPN reach).
#   close   Remove every allow rule for port 2105 — post-event lockdown.
#   status  Firewall state, rules for the port, and whether anything listens.
#   check   Unprivileged probe: nofirewall | inactive | needs-root (for launchers).
#
# Changes need root. For passwordless use from the launcher, run once per server:
#   sudo bash scripts/setup-firewall-access.sh
# (installs /usr/local/bin/tabulation-firewall + a scoped sudoers entry)
#
# Flags: --dry-run   print what would change; touch nothing.
set -euo pipefail

PORT="${TABULATION_PORT:-2105}"
CMD="${1:-status}"
[[ $# -gt 0 ]] && shift
DRY=0
for a in "$@"; do [[ "$a" == "--dry-run" ]] && DRY=1; done

err() { echo "ERROR: $*" >&2; }

# Test hooks (used ONLY by scripts/tests/firewall_test.sh — never set in production):
#   TABULATION_FIREWALL_TEST_ROOT=1  skip the EUID check (the harness stubs ufw, so no
#                                    real firewall operation can happen without root anyway)
#   TABULATION_UFW_CONF=<path>       alternate ufw.conf location for hermetic tests
need_root() {
  [[ ${TABULATION_FIREWALL_TEST_ROOT:-} == "1" ]] && return 0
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
  local f="${TABULATION_UFW_CONF:-/etc/ufw/ufw.conf}"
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
int2ip() { local n=$1; echo "$(( (n>>24)&255 )).$(( (n>>16)&255 )).$(( (n>>8)&255 )).$(( n&255 ))"; }

# LAN CIDRs of this host: one "NET/BITS" per global IPv4 address, deduplicated.
# Uses each interface's ACTUAL prefix length (not a hardcoded /24).
lan_cidrs() {
  ip -4 -o addr show scope global 2>/dev/null \
  | awk '{split($4,a,"/"); print a[1], a[2]}' \
  | while read -r hip bits; do
      [[ $hip =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ && $bits =~ ^[0-9]+$ ]] || continue
      (( bits >= 0 && bits <= 32 )) || continue
      local n m
      n=$(ip2int "$hip")
      if (( bits == 0 )); then m=0; else m=$(( (0xFFFFFFFF << (32 - bits)) & 0xFFFFFFFF )); fi
      printf '%s/%s\n' "$(int2ip $(( n & m )))" "$bits"
    done | awk '!seen[$0]++'
}

# CIDRs to allow in setup: explicit override wins, else auto-computed.
setup_cidrs() {
  if [[ -n ${TABULATION_FIREWALL_CIDR:-} ]]; then echo "$TABULATION_FIREWALL_CIDR"; return 0; fi
  lan_cidrs
}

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

# Does one ufw-status line cover this host (Anywhere, or a CIDR containing any
# of our IPs)? Interface-pinned rules ("... on eth0") never count as LAN coverage.
line_covers_host() {
  local line=$1 src hip
  [[ $line == *" on "* ]] && return 1
  src=$(rule_source "$line")
  [[ $src == "Anywhere" ]] && return 0
  if [[ $src == */* ]]; then
    for hip in $(host_ips); do cidr_has "$src" "$hip" && return 0; done
  fi
  return 1
}

# Does any existing rule for our port cover at least one of this host's IPs?
# echoes: covered:anywhere | covered:<cidr> | not-covered
port_coverage() {
  local line src
  while IFS= read -r line; do
    [[ -z $line ]] && continue
    if line_covers_host "$line"; then
      src=$(rule_source "$line")
      [[ $src == "Anywhere" ]] && { echo "covered:anywhere"; return 0; }
      echo "covered:$src"; return 0
    fi
  done < <(port_lines)
  echo "not-covered"
}

# Numbered ufw rules for our port, highest first (deleting shifts numbers down).
port_rule_nums() {
  ufw status numbered 2>/dev/null | grep -E "(^|[^0-9])${PORT}([^0-9]|$)" \
    | sed -nE 's/^[[:space:]]*\[ *([0-9]+)\].*/\1/p' | sort -rn || true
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

  local cidrs; mapfile -t cidrs < <(setup_cidrs)
  if (( ${#cidrs[@]} == 0 )); then
    # No global IPv4 found (or bad override): fall back to any-source with a warning.
    echo "WARNING: could not determine this host's LAN subnet(s)."
    if (( DRY )); then echo "DRY-RUN: would run: ufw allow $PORT/tcp"; return 0; fi
    ufw allow "$PORT/tcp" >/dev/null
    echo "OK: allowed inbound TCP $PORT from ANY source (fallback — no local IP found)."
    echo "    Tighten later with: TABULATION_FIREWALL_CIDR=<net/bits> bash scripts/firewall.sh setup"
    return 0
  fi

  # Not covered: existing rules for the port are stale (wrong subnet). Replace them.
  local nums n
  nums=$(port_rule_nums)
  if [[ -n $nums ]]; then
    echo "NOTE: ufw has rule(s) for port $PORT that don't cover this machine — replacing:"
    port_lines | sed 's/[[:space:]]*$//' | sed 's/^/        stale: /'
    host_ips | sed 's/^/      this host: /'
    for n in $nums; do
      if (( DRY )); then echo "DRY-RUN: would run: ufw delete $n"; continue; fi
      if ufw --force delete "$n" >/dev/null 2>&1; then echo "        deleted stale rule #$n"
      else err "could not delete stale rule #$n — aborting setup to avoid double coverage"; exit 1; fi
    done
  fi

  for n in "${cidrs[@]}"; do
    if (( DRY )); then echo "DRY-RUN: would run: ufw allow from $n to any port $PORT proto tcp"; continue; fi
    ufw allow from "$n" to any port "$PORT" proto tcp >/dev/null \
      || { err "ufw allow failed for $n"; exit 1; }
    echo "OK: allowed inbound TCP $PORT from $n (this host's LAN subnet)."
  done
  if (( ${#cidrs[@]} > 1 )); then
    echo "    (multi-homed host — allowed from ${#cidrs[@]} subnets)"
  fi
  echo "    Judges on those subnets can reach the app. Wider scope if needed:"
  echo "      TABULATION_FIREWALL_CIDR=<net/bits> sudo -E bash scripts/firewall.sh setup"
}

cmd_close() {
  if ! have_ufw; then echo "OK: no ufw installed — nothing to close."; return 0; fi
  case "$(ufw_conf_state)" in
    no) echo "OK: ufw is INACTIVE — nothing is blocked; port $PORT was never exposed via ufw."; return 0 ;;
  esac
  need_root
  # numbered rules for our port, highest number first (deleting shifts numbers down)
  local nums n found=0
  nums=$(port_rule_nums)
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
