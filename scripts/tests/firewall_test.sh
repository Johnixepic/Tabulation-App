#!/usr/bin/env bash
# firewall_test.sh: stubbed tests for scripts/firewall.sh. No root required.
#
# Runs the real firewall.sh against fake `ufw`, `ip`, and `ss` shims (a temp dir
# prepended to PATH) plus two test-only hooks in firewall.sh
# (TABULATION_FIREWALL_TEST_ROOT, TABULATION_UFW_CONF), so every branch can be
# exercised deterministically on any machine: scoped setup, stale-rule
# replacement, idempotent no-ops, CIDR override, close/lockdown, dry-run, and
# the unprivileged check probe.
#
# Run: bash scripts/tests/firewall_test.sh   (exits non-zero on any failure)
set -uo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
FW="$HERE/../firewall.sh"
[[ -f $FW ]] || { echo "ERROR: firewall.sh not found at $FW" >&2; exit 1; }

PASS=0; FAIL=0
tmpdir=$(mktemp -d) || { echo "no tmpdir" >&2; exit 1; }
trap 'rm -rf "$tmpdir"' EXIT

STUB="$tmpdir/bin"; mkdir -p "$STUB"
STATE="$tmpdir/ufw-rules.txt"   # one rule per line: NUM|PORT/proto|SRC
UFWCONF="$tmpdir/ufw.conf"      # stub ufw config (ENABLED=yes)
echo "ENABLED=yes" > "$UFWCONF"
NEXTF="$tmpdir/next.txt"; echo 10 > "$NEXTF"

# --- fake ufw ------------------------------------------------------------------
cat > "$STUB/ufw" <<'SHIM'
#!/usr/bin/env bash
# state file lines: NUM|PORT/proto|SRC   (SRC=Anywhere or CIDR)
state="${FW_STUB_STATE:?}"
next_file="${FW_STUB_NEXT:?}"

case "${1:-}" in
  status)
    numbered=0; [[ ${2:-} == "numbered" ]] && numbered=1
    echo "Status: active"
    while IFS='|' read -r num rule src; do
      [[ -z $num ]] && continue
      if (( numbered )); then
        printf '[%s] %-14s ALLOW IN   %s\n' "$num" "$rule" "$src"
      else
        printf '%-14s ALLOW IN   %s\n' "$rule" "$src"
      fi
    done < "$state"
    ;;
  allow)
    shift
    # forms: "allow PORT/tcp" | "allow from CIDR to any port P proto tcp"
    if [[ ${1:-} == "from" ]]; then
      cidr=$2; shift 4                      # from CIDR to any → next is "port"
      [[ ${1:-} == "port" ]] && shift       # now $1 = P, then "proto tcp"
      port=${1%%/*}; src=$cidr
    else
      port=${1%%/*}; src=Anywhere
    fi
    num=$(cat "$next_file")
    echo "$num|$port/tcp|$src" >> "$state"
    echo "Rules updated."
    ;;
  --force)
    case ${2:-} in
      # NB: `grep -v` exits 1 when it selects no lines (deleting the LAST rule), so
      # that's success here, so don't let it fail the delete.
      delete) grep -v "^$3|" "$state" > "$state.new" || true; mv "$state.new" "$state" ;;
    esac
    ;;
esac
SHIM

# --- fake ip (one global IPv4; address/prefix from FW_STUB_IP / FW_STUB_PREFIX) --
cat > "$STUB/ip" <<'SHIM'
#!/usr/bin/env bash
echo "2: wlan0    inet ${FW_STUB_IP}/${FW_STUB_PREFIX} brd 192.168.1.255 scope global wlan0\\       valid_lft forever preferred_lft forever"
SHIM

# --- fake ss (nothing listening) -------------------------------------------------
cat > "$STUB/ss" <<'SHIM'
#!/usr/bin/env bash
exit 0
SHIM

chmod +x "$STUB/"*

check() { # check DESC EXPECTED_SUBSTRING OUTPUT
  local desc=$1 want=$2 out=$3
  if [[ $out == *"$want"* ]]; then PASS=$((PASS+1)); echo "ok   - $desc"
  else FAIL=$((FAIL+1)); echo "FAIL - $desc"; echo "       wanted: $want"; echo "       got:    $out"; fi
}

# run_fw [ENV=val ...]: run firewall.sh with stubs + test hooks; extra ENV= overrides.
run_fw() {
  local envs=() cmd=("$@")
  # split leading KEY=val pairs from the command (command = setup|close|status|check [--dry-run])
  while [[ ${cmd[0]} == *=* ]]; do envs+=("${cmd[0]}"); cmd=("${cmd[@]:1}"); done
  ( export PATH="$STUB:$PATH" FW_STUB_STATE="$STATE" FW_STUB_NEXT="$NEXTF" \
           TABULATION_FIREWALL_TEST_ROOT=1 TABULATION_UFW_CONF="$UFWCONF" \
           "${envs[@]}"
    bash "$FW" "${cmd[@]}" )
}

host() { export FW_STUB_IP=$1 FW_STUB_PREFIX=${2:-24}; }
reset_state() { : > "$STATE"; }

# === 1. setup on empty firewall → scoped rule for the host's subnet ==============
host 192.168.1.27 24; reset_state
out=$(run_fw setup)
check "setup adds subnet-scoped rule" "allowed inbound TCP 2105 from 192.168.1.0/24" "$out"
check "scoped rule recorded in ufw state" "2105/tcp|192.168.1.0/24" "$(cat "$STATE")"

# === 2. setup again → idempotent no-op ===========================================
out=$(run_fw setup)
check "setup is idempotent (no-op)" "already allowed for this machine (covered:192.168.1.0/24)" "$out"
[[ $(wc -l < "$STATE") -eq 1 ]] && { PASS=$((PASS+1)); echo "ok   - no duplicate rules added"; } \
                               || { FAIL=$((FAIL+1)); echo "FAIL - duplicate rules: $(cat "$STATE")"; }

# === 3. network changed → stale rule replaced =====================================
host 192.168.0.50 24   # moved networks; the 192.168.1.0/24 rule no longer covers us
out=$(run_fw setup)
check "stale rule detected + replaced" "deleted stale rule" "$out"
check "new scoped rule for new subnet" "allowed inbound TCP 2105 from 192.168.0.0/24" "$out"
[[ $(wc -l < "$STATE") -eq 1 ]] && grep -q "2105/tcp|192.168.0.0/24" "$STATE" \
  && { PASS=$((PASS+1)); echo "ok   - stale rule removed, exactly one covering rule"; } \
  || { FAIL=$((FAIL+1)); echo "FAIL - state: $(cat "$STATE")"; }

# === 4. Anywhere rule counts as covered (no-op) ===================================
echo "10|2105/tcp|Anywhere" > "$STATE"
out=$(run_fw setup)
check "anywhere rule accepted as covered" "already allowed from anywhere" "$out"

# === 5. TABULATION_FIREWALL_CIDR override =========================================
host 192.168.1.27 24; reset_state
out=$(run_fw TABULATION_FIREWALL_CIDR=10.0.0.0/8 setup)
check "CIDR override honored" "allowed inbound TCP 2105 from 10.0.0.0/8" "$out"
check "override rule recorded" "2105/tcp|10.0.0.0/8" "$(cat "$STATE")"

# === 6. dry-run touches nothing ====================================================
reset_state
out=$(run_fw setup --dry-run)
check "dry-run prints intent" "DRY-RUN: would run: ufw allow from 192.168.1.0/24 to any port 2105 proto tcp" "$out"
[[ -s $STATE ]] && { FAIL=$((FAIL+1)); echo "FAIL - dry-run mutated state"; } \
               || { PASS=$((PASS+1)); echo "ok   - dry-run left ufw state untouched"; }

# === 7. close deletes every rule for the port =====================================
printf '5|ssh/tcp|Anywhere\n' > "$STATE"          # unrelated rule must survive
echo "11|2105/tcp|192.168.1.0/24" >> "$STATE"
echo "12|2105/tcp|10.0.0.0/8" >> "$STATE"
out=$(run_fw close)
check "close reports deletions" "deleted rule #12" "$out"
check "close deletes second rule too" "deleted rule #11" "$out"
grep -q "5|ssh/tcp|Anywhere" "$STATE" && { PASS=$((PASS+1)); echo "ok   - unrelated port untouched"; } \
                                      || { FAIL=$((FAIL+1)); echo "FAIL - ssh rule lost: $(cat "$STATE")"; }
! grep -q 2105 "$STATE" && { PASS=$((PASS+1)); echo "ok   - all :2105 rules gone"; } \
                        || { FAIL=$((FAIL+1)); echo "FAIL - leftover: $(cat "$STATE")"; }

# === 8. close with no rules → clean message ========================================
reset_state
out=$(run_fw close)
check "close no-op when nothing open" "nothing to close" "$out"

# === 9. check probe (unprivileged path) ============================================
out=$(run_fw check)
check "check probe returns needs-root for active ufw" "needs-root" "$out"
echo "ENABLED=no" > "$UFWCONF"
out=$(run_fw check)
check "check probe returns inactive when ufw off" "inactive" "$out"
echo "ENABLED=yes" > "$UFWCONF"

# === 10. TABULATION_PORT override is respected =====================================
host 192.168.1.27 24; reset_state
out=$(run_fw TABULATION_PORT=9000 setup)
check "TABULATION_PORT override works" "allowed inbound TCP 9000 from 192.168.1.0/24" "$out"

# === 11. non-/24 prefix length is honored ==========================================
host 10.5.5.5 16; reset_state
out=$(run_fw setup)
check "actual interface prefix used (/16)" "allowed inbound TCP 2105 from 10.5.0.0/16" "$out"

echo
echo "== firewall.sh tests: $PASS passed, $FAIL failed =="
[[ $FAIL -eq 0 ]] || exit 1