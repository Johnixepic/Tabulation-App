#!/usr/bin/env python3
"""launcher.py — the one and only entry point for the Tabulation App.

Replaces every platform-specific script (setup.sh/.bat, update.sh/.bat,
TabulationApp.sh/.bat, scripts/firewall.sh, scripts/windows/firewall.ps1,
scripts/setup-firewall-access.sh). Pure stdlib; the same commands work on
Linux, macOS and Windows.

Usage:
    python3 launcher.py                    launch everything (default):
                                           install -> firewall -> serve daphne
    python3 launcher.py install            idempotent install only (no serve)
    python3 launcher.py update             git pull --ff-only -> install -> restart service
    python3 launcher.py serve              port guard + banner + daphne only
                                           (for services / already-installed boxes)
    python3 launcher.py status             firewall + listener status for the port
    python3 launcher.py close              post-event lockdown: remove every inbound
                                           allow rule for the port
    python3 launcher.py firewall <cmd>     setup | close | status | check  [--dry-run]
    python3 launcher.py setup-firewall-access
                                           ONE-TIME (Linux, needs sudo): install a
                                           passwordless root helper so `launch` can
                                           manage ufw without prompting

Environment:
    TABULATION_PORT=<port>             override the event port (default 2105)
    TABULATION_FIREWALL_CIDR=<net/bits>    widen firewall scope deliberately
                                       (e.g. multi-subnet venues, VPN reach)
    TABULATION_SETUP_QUIET=1           suppress install's closing summary

Test-only hooks (never set in production):
    TABULATION_FIREWALL_TEST_ROOT=1     skip the root check (unit tests stub ufw)
    TABULATION_UFW_CONF=<path>          alternate ufw.conf location for hermetic tests
"""
from __future__ import annotations

import hashlib
import ipaddress
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
IS_WIN = sys.platform == "win32"
IS_LINUX = sys.platform.startswith("linux")

# --- PyInstaller bundle support ------------------------------------------------
# When compiled (packaging/windows/TabulationLauncher.spec) the code tree lives
# read-only inside sys._MEIPASS while user data (.env, db.sqlite3, staticfiles/,
# media/) must stay writable next to the exe — the same contract as
# packaging/windows/entry.py. settings.py honours TABULATION_APP_DIR /
# TABULATION_BUNDLE_DIR; a source checkout leaves both unset and everything
# resolves under ROOT as before. Frozen mode also forces autobahn's pure-Python
# WebSocket codecs (its C accelerator reads .c sources at import time).
FROZEN = bool(getattr(sys, "frozen", False))


def _frozen_app_dir() -> Path:
    """Writable directory for user data in a frozen build: next to the exe,
    falling back to %LOCALAPPDATA%\\TabulationApp when that is read-only."""
    exe_dir = Path(sys.executable).resolve().parent
    probe = exe_dir / ".tabulation-write-test"
    try:
        probe.touch()
        probe.unlink()
        return exe_dir
    except OSError:
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "TabulationApp"
        base.mkdir(parents=True, exist_ok=True)
        print(f"[warn] {exe_dir} is not writable — user data goes to {base}")
        return base


if FROZEN:
    os.environ.setdefault("AUTOBAHN_USE_NVX", "0")
    os.environ["TABULATION_APP_DIR"] = str(_frozen_app_dir())
    os.environ.setdefault("TABULATION_BUNDLE_DIR", str(getattr(sys, "_MEIPASS", ROOT)))

APP_DIR = Path(os.environ.get("TABULATION_APP_DIR") or ROOT)

PORT = int(os.environ.get("TABULATION_PORT", "2105"))
VENV_PY = ROOT / ".venv" / ("Scripts/python.exe" if IS_WIN else "bin/python")
DEPS_STAMP = ROOT / ".venv" / ".deps-stamp"
REQ_TXT = ROOT / "requirements.txt"


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------

def err(msg: str) -> None:
    print(f"ERROR: {msg}", file=sys.stderr)


def fail(msg: str, code: int = 1) -> None:
    err(msg)
    sys.exit(code)


def run(args, capture: bool = False, env=None):
    """The single subprocess seam — tests monkeypatch this."""
    kw = {}
    if capture:
        kw["capture_output"] = True
        kw["text"] = True
    if env is not None:
        kw["env"] = env
    return subprocess.run([str(a) for a in args], **kw)


def have(cmd: str) -> bool:
    return shutil.which(cmd) is not None


def is_admin() -> bool:
    if IS_WIN:
        try:
            import ctypes
            return bool(ctypes.windll.shell32.IsUserAnAdmin())
        except Exception:
            return False
    return hasattr(os, "geteuid") and os.geteuid() == 0


def lan_ip() -> str:
    """This host's primary LAN IPv4. UDP-route trick: connect() sends nothing,
    the kernel just picks the source address for the route — no subprocess,
    works on headless/offline boxes (empty string when there is no route)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("1.1.1.1", 80))
        return s.getsockname()[0]
    except OSError:
        return ""
    finally:
        s.close()


def port_in_use(port: int) -> bool:
    """True when something already holds the port — mirrors what daphne's
    bind(0.0.0.0) would hit as EADDRINUSE."""
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.bind(("", port))
        return False
    except OSError:
        return True
    finally:
        s.close()


def open_browser_later(port: int, delay: float = 2.0) -> None:
    """Best-effort browser open once daphne is up (harmless on headless boxes)."""
    url = f"http://127.0.0.1:{port}/"

    def _open():
        try:
            webbrowser.open(url)
        except Exception:
            pass

    threading.Timer(delay, _open).start()


# ---------------------------------------------------------------------------
# Firewall engine — Linux (ufw backend), port of scripts/firewall.sh
# ---------------------------------------------------------------------------
# Manages exactly one thing: inbound TCP $PORT for the tabulation app.
#   setup  idempotent + tight: no-op without an active firewall or when an
#          existing rule already covers this machine's IP; otherwise deletes
#          stale rules for the port (e.g. allowed from 192.168.0.x while you're
#          on 192.168.1.y) and allows the port from THIS host's LAN subnet(s),
#          computed from the live interfaces — moving networks self-heal at
#          every launch. Override with TABULATION_FIREWALL_CIDR=<net/bits>.
#   close  remove every allow rule for the port — post-event lockdown.

def _need_root(cmd: str) -> None:
    if os.environ.get("TABULATION_FIREWALL_TEST_ROOT") == "1":
        return
    if is_admin():
        return
    err(f"'{cmd}' needs root.")
    print(f"  try:  sudo python3 launcher.py firewall {cmd}")
    print("  (one-time passwordless setup: sudo python3 launcher.py setup-firewall-access)")
    sys.exit(1)


def _have_ufw() -> bool:
    return have("ufw")


def ufw_conf_state() -> str:
    """yes | no | unknown — unprivileged probe of ufw.conf (world-readable)."""
    f = Path(os.environ.get("TABULATION_UFW_CONF", "/etc/ufw/ufw.conf"))
    try:
        text = f.read_text(errors="replace")
    except OSError:
        return "unknown"
    if re.search(r"^\s*ENABLED\s*=\s*yes", text, re.M):
        return "yes"
    if re.search(r"^\s*ENABLED\s*=\s*no", text, re.M):
        return "no"
    return "unknown"


def _ufw_status() -> str:
    r = run(["ufw", "status"], capture=True)
    return r.stdout if r.returncode == 0 else ""


def port_lines():
    """Lines of `ufw status` that mention our port (not 18080/80800 etc.)."""
    pat = re.compile(rf"(^|[^0-9]){PORT}([^0-9]|$)")
    return [ln for ln in _ufw_status().splitlines() if pat.search(ln)]


def rule_source(line: str) -> str:
    """Source column of a ufw-status line: last field, ignoring a trailing "(v6)."""
    parts = line.split()
    if not parts:
        return ""
    src = parts[-1]
    if src == "(v6)" and len(parts) >= 2:
        src = parts[-2]
    return src


def _global_ipv4_lines():
    r = run(["ip", "-4", "-o", "addr", "show", "scope", "global"], capture=True)
    return r.stdout.splitlines() if r.returncode == 0 else []


def lan_cidrs():
    """One 'NET/BITS' per global IPv4 address, deduplicated — uses each
    interface's ACTUAL prefix length (not a hardcoded /24)."""
    out = []
    for line in _global_ipv4_lines():
        parts = line.split()
        if len(parts) < 4 or "/" not in parts[3]:
            continue
        try:
            net = ipaddress.ip_network(parts[3], strict=False)
        except ValueError:
            continue
        if net.version != 4:
            continue
        entry = f"{net.network_address}/{net.prefixlen}"
        if entry not in out:
            out.append(entry)
    return out


def host_ips():
    ips = []
    for line in _global_ipv4_lines():
        parts = line.split()
        if len(parts) >= 4 and "/" in parts[3]:
            ips.append(parts[3].split("/")[0])
    return ips


def setup_cidrs():
    """CIDRs to allow in setup: explicit override wins, else auto-computed."""
    override = os.environ.get("TABULATION_FIREWALL_CIDR", "")
    return [override] if override else lan_cidrs()


def line_covers_host(line: str) -> bool:
    """Does one ufw-status line cover this host (Anywhere, or a CIDR containing
    any of our IPs)? Interface-pinned rules ('... on eth0') never count."""
    if " on " in line:
        return False
    src = rule_source(line)
    if src == "Anywhere":
        return True
    if "/" in src:
        try:
            net = ipaddress.ip_network(src, strict=False)
        except ValueError:
            return False
        for hip in host_ips():
            try:
                if ipaddress.ip_address(hip) in net:
                    return True
            except ValueError:
                continue
    return False


def port_coverage() -> str:
    """covered:anywhere | covered:<cidr> | not-covered"""
    for line in port_lines():
        if line_covers_host(line):
            src = rule_source(line)
            return "covered:anywhere" if src == "Anywhere" else f"covered:{src}"
    return "not-covered"


def port_rule_nums():
    """Numbered ufw rules for our port, highest first (deleting shifts numbers)."""
    pat = re.compile(rf"(^|[^0-9]){PORT}([^0-9]|$)")
    nums = []
    r = run(["ufw", "status", "numbered"], capture=True)
    if r.returncode == 0:
        for line in r.stdout.splitlines():
            if not pat.search(line):
                continue
            m = re.match(r"^\s*\[\s*(\d+)\]", line)
            if m:
                nums.append(int(m.group(1)))
    return sorted(nums, reverse=True)


def fw_setup(dry: bool = False) -> int:
    if not _have_ufw():
        print(f"OK: no ufw firewall installed — port {PORT} is reachable; nothing to do.")
        return 0
    if ufw_conf_state() == "no":
        print(f"OK: ufw is INACTIVE — nothing is blocked; port {PORT} is reachable.")
        return 0
    _need_root("setup")
    head1 = _ufw_status().splitlines()[:1]
    if head1 and "inactive" in head1[0]:
        print(f"OK: ufw is INACTIVE — nothing is blocked; port {PORT} is reachable.")
        return 0

    cov = port_coverage()
    if cov == "covered:anywhere":
        print(f"OK: port {PORT} already allowed from anywhere (ufw).")
        return 0
    if cov.startswith("covered:"):
        print(f"OK: port {PORT} already allowed for this machine ({cov}).")
        return 0

    cidrs = setup_cidrs()
    if not cidrs:
        # No global IPv4 found (or bad override): fall back to any-source with a warning.
        print("WARNING: could not determine this host's LAN subnet(s).")
        if dry:
            print(f"DRY-RUN: would run: ufw allow {PORT}/tcp")
            return 0
        if run(["ufw", "allow", f"{PORT}/tcp"]).returncode != 0:
            err("ufw allow failed (fallback any-source)")
            return 1
        print(f"OK: allowed inbound TCP {PORT} from ANY source (fallback — no local IP found).")
        print("    Tighten later with: TABULATION_FIREWALL_CIDR=<net/bits> python3 launcher.py firewall setup")
        return 0

    # Not covered: existing rules for the port are stale (wrong subnet). Replace them.
    nums = port_rule_nums()
    if nums:
        print(f"NOTE: ufw has rule(s) for port {PORT} that don't cover this machine — replacing:")
        for ln in port_lines():
            print(f"        stale: {ln.rstrip()}")
        for hip in host_ips():
            print(f"      this host: {hip}")
        for n in nums:
            if dry:
                print(f"DRY-RUN: would run: ufw delete {n}")
                continue
            if run(["ufw", "--force", "delete", str(n)]).returncode == 0:
                print(f"        deleted stale rule #{n}")
            else:
                err(f"could not delete stale rule #{n} — aborting setup to avoid double coverage")
                return 1

    for cidr in cidrs:
        if dry:
            print(f"DRY-RUN: would run: ufw allow from {cidr} to any port {PORT} proto tcp")
            continue
        if run(["ufw", "allow", "from", cidr, "to", "any", "port", str(PORT), "proto", "tcp"]).returncode != 0:
            err(f"ufw allow failed for {cidr}")
            return 1
        print(f"OK: allowed inbound TCP {PORT} from {cidr} (this host's LAN subnet).")
    if len(cidrs) > 1:
        print(f"    (multi-homed host — allowed from {len(cidrs)} subnets)")
    print("    Judges on those subnets can reach the app. Wider scope if needed:")
    print("      TABULATION_FIREWALL_CIDR=<net/bits> sudo -E python3 launcher.py firewall setup")
    return 0


def fw_close(dry: bool = False) -> int:
    if not _have_ufw():
        print("OK: no ufw installed — nothing to close.")
        return 0
    if ufw_conf_state() == "no":
        print(f"OK: ufw is INACTIVE — nothing is blocked; port {PORT} was never exposed via ufw.")
        return 0
    _need_root("close")
    nums = port_rule_nums()
    if not nums:
        print(f"OK: no ufw rules for port {PORT} — nothing to close.")
        return 0
    found = False
    for n in nums:
        if dry:
            print(f"DRY-RUN: would run: ufw delete {n}")
            found = True
            continue
        if run(["ufw", "--force", "delete", str(n)]).returncode == 0:
            print(f"deleted rule #{n} (port {PORT})")
            found = True
        else:
            err(f"could not delete rule #{n}")
    if found:
        print(f"OK: port {PORT} is now closed by the firewall. Reopen with: python3 launcher.py firewall setup")
        return 0
    err("found rules but deleted none — check 'sudo ufw status numbered'.")
    return 1


def fw_status() -> int:
    print(f"== Tabulation App firewall status (port {PORT}) ==")
    if port_in_use(PORT):
        print(f"listener : something IS listening on :{PORT}")
    else:
        print(f"listener : nothing listening on :{PORT} (is daphne running?)")
    if not _have_ufw():
        print(f"firewall : ufw NOT installed — no OS-level blocking; port {PORT} should be reachable.")
        return 0
    if ufw_conf_state() == "no":
        print(f"firewall : ufw INSTALLED but INACTIVE — nothing is blocked; port {PORT} should be reachable.")
        return 0
    _need_root("status")
    head1 = _ufw_status().splitlines()[:1]
    if head1 and "inactive" in head1[0]:
        print(f"firewall : ufw INACTIVE — nothing is blocked; port {PORT} should be reachable.")
        return 0
    print(f"firewall : ufw ACTIVE. Rules mentioning port {PORT}:")
    out = [ln for ln in run(["ufw", "status", "numbered"], capture=True).stdout.splitlines()
           if re.search(rf"(^|[^0-9]){PORT}([^0-9]|$)", ln)]
    if not out:
        print(f"        (none — inbound {PORT} is BLOCKED by the firewall!)")
        print("        fix: python3 launcher.py firewall setup   (or: sudo -n tabulation-firewall setup)")
        return 0
    for ln in out:
        print(f"        {ln}")
    cov = port_coverage()
    if cov == "covered:anywhere":
        print("        -> covers this machine from anywhere.")
    elif cov.startswith("covered:"):
        print(f"        -> covers this machine ({cov}).")
    else:
        print("        WARNING: none of these rules cover this machine's IP(s):")
        for hip in host_ips():
            print(f"          {hip}")
        print("        fix: python3 launcher.py firewall setup   (or: sudo -n tabulation-firewall setup)")
    return 0


def _fw_check_state() -> str:
    """Unprivileged probe used by `launch`: is there anything for root to do?
    nofirewall | inactive | needs-root"""
    if not _have_ufw():
        return "nofirewall"
    state = ufw_conf_state()
    if state == "no":
        return "inactive"
    if state == "yes":
        return "needs-root"
    # conf unreadable: fall back to ufw's own report (works unprivileged enough)
    head1 = _ufw_status().splitlines()[:1]
    return "inactive" if head1 and "inactive" in head1[0] else "needs-root"


def fw_check() -> int:
    print(_fw_check_state())
    return 0


# ---------------------------------------------------------------------------
# Firewall engine — Windows (Windows Defender Firewall)
# Port of scripts/windows/firewall.ps1. The rule logic runs as embedded
# PowerShell object queries (Get-/New-/Remove-NetFirewallRule): locale-proof,
# unlike parsing `netsh show rule` text output, whose field labels are
# localized. Invoked exactly the way TabulationApp.bat always has:
#   powershell -NoProfile -ExecutionPolicy Bypass -File <script>
# Rules use the built-in "LocalSubnet" address keyword, so they follow DHCP
# changes automatically — no stale-subnet trap. Idempotent setup; `close`
# removes EVERY inbound allow rule for the port (post-event lockdown).
# ---------------------------------------------------------------------------

_PS_ENGINE = r"""
$ErrorActionPreference = 'SilentlyContinue'
$Port = __PORT__
$RuleName = "Tabulation App (TCP $Port)"
function Get-InboundAllowRules([int]$p) {
    Get-NetFirewallRule -Direction Inbound -Action Allow |
        Where-Object { ($_ | Get-NetFirewallPortFilter).LocalPort -contains "$p" }
}
$mode = '__MODE__'
switch ($mode) {
    'setup' {
        $admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
        if (-not $admin) {
            Write-Host 'ERROR: setup needs an elevated prompt.'
            Write-Host 'Run via the launcher (it self-elevates), or from an elevated PowerShell.'
            exit 1
        }
        $existing = Get-NetFirewallRule -DisplayName $RuleName
        if ($existing) {
            # Idempotent: verify the rule still covers LocalSubnet + TCP, else rebuild.
            $pf = $existing | Get-NetFirewallPortFilter
            $af = $existing | Get-NetFirewallAddressFilter
            $ok = ($pf.Protocol -eq 'TCP') -and ($pf.LocalPort -eq "$Port") -and ($af.RemoteAddress -contains 'LocalSubnet')
            if ($ok) {
                Write-Host "OK: rule '$RuleName' already present (TCP $Port, LocalSubnet)."
                exit 0
            }
            Write-Host "Rebuilding stale rule '$RuleName'..."
            Remove-NetFirewallRule -DisplayName $RuleName | Out-Null
        }
        New-NetFirewallRule -DisplayName $RuleName -Direction Inbound -Action Allow -Protocol TCP -LocalPort $Port -RemoteAddress LocalSubnet -Profile Any | Out-Null
        Write-Host "OK: opened TCP $Port to the local subnet (rule '$RuleName')."
    }
    'close' {
        $admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
        if (-not $admin) {
            Write-Host 'ERROR: close needs an elevated prompt.'
            exit 1
        }
        $rules = @(Get-InboundAllowRules $Port)
        if ($rules.Count -eq 0) {
            Write-Host "OK: no inbound allow rules for TCP $Port - already closed."
            exit 0
        }
        $rules | Remove-NetFirewallRule
        Write-Host "Closed: removed $($rules.Count) inbound rule(s) for TCP $Port."
    }
    'status' {
        # Works without elevation (read-only query).
        $rules = @(Get-InboundAllowRules $Port)
        if ($rules.Count -eq 0) {
            Write-Host "CLOSED: no inbound allow rules for TCP $Port on this machine."
            exit 0
        }
        foreach ($r in $rules) {
            $pf = $r | Get-NetFirewallPortFilter
            $af = $r | Get-NetFirewallAddressFilter
            Write-Host "OPEN: '$($r.DisplayName)' - $($pf.Protocol)/$($pf.LocalPort)"
            Write-Host "      remote addresses: $($af.RemoteAddress -join ', ')"
        }
    }
}
"""


def _win_powershell(mode: str, capture: bool = False):
    """Run the embedded firewall engine in one mode; returns a CompletedProcess."""
    import tempfile
    script = _PS_ENGINE.replace("__PORT__", str(PORT)).replace("__MODE__", mode)
    fd, path = tempfile.mkstemp(suffix=".ps1", prefix="tabulation-fw-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(script)
        return run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", path],
                   capture=capture)
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass


def win_elevate(mode: str) -> bool:
    """Trigger one UAC prompt that re-runs the firewall helper elevated and
    waits — the exact pattern TabulationApp.bat used. Returns True when the
    elevated helper was started (caller re-checks the result).

    Source checkout: `python.exe launcher.py firewall <mode>`.
    Frozen exe:     `TabulationLauncher.exe firewall <mode>` (re-exec itself).
    Arguments are individually double-quoted so paths with spaces survive."""
    args = [] if FROZEN else [str(ROOT / "launcher.py")]
    args += ["firewall", mode]
    quoted = ",".join(f"'\"{a}\"'" for a in args)
    cmd = (
        f"try {{ Start-Process -FilePath '{sys.executable}' "
        f"-ArgumentList @({quoted}) -Verb RunAs -Wait }} catch {{ exit 1 }}"
    )
    return run(["powershell", "-NoProfile", "-Command", cmd]).returncode == 0


def win_open_port() -> bool:
    """Make TCP $PORT reachable for judges on the LAN — best-effort, never
    blocks startup (mirrors TabulationApp.bat): already-open → done; elevated
    → run setup directly; otherwise one UAC prompt, then re-check in THIS
    window so the operator sees the result. Returns True when open."""
    r = _win_powershell("status", capture=True)
    if "OPEN:" in (r.stdout or ""):
        print(f"Firewall: TCP {PORT} is already open to the local subnet.")
        return True
    if not have("powershell"):
        err("PowerShell not found — cannot manage the Windows firewall.")
        return False
    if is_admin():
        print(f"Firewall: TCP {PORT} is CLOSED — opening it for judges on the LAN...")
        _win_powershell("setup")
    else:
        print(f"Firewall: TCP {PORT} is CLOSED — opening it (approve the UAC prompt)...")
        win_elevate("setup")
    r = _win_powershell("status", capture=True)
    if "OPEN:" in (r.stdout or ""):
        print(f"Firewall: TCP {PORT} is now OPEN to the local subnet — judges can connect.")
        return True
    print()
    print("NOTE: couldn't open the firewall automatically (declined, or it failed).")
    print("      If judges on other devices cannot reach this machine, run from an")
    print(f"      elevated prompt:  python launcher.py firewall setup")
    print("      Launching anyway — http://127.0.0.1:%d/ still works." % PORT)
    print()
    return False


# ---------------------------------------------------------------------------
# Install — idempotent; mirrors setup.sh / setup.bat step for step
# ---------------------------------------------------------------------------

def read_version() -> str:
    try:
        return (ROOT / "VERSION").read_text(encoding="utf-8").strip() or "dev"
    except OSError:
        bundle = Path(os.environ.get("TABULATION_BUNDLE_DIR") or ROOT)
        try:
            return (bundle / "VERSION").read_text(encoding="utf-8").strip() or "dev"
        except OSError:
            return "dev"


def _req_hash() -> str:
    data = REQ_TXT.read_bytes() if REQ_TXT.exists() else b""
    return hashlib.sha256(data).hexdigest()


def _ensure_pip(py) -> bool:
    """Some venvs (uv-built, distro-stripped) ship without pip — bootstrap it."""
    if run([py, "-m", "pip", "--version"], capture=True).returncode == 0:
        return True
    print("== Bootstrapping pip into virtualenv ==")
    return run([py, "-m", "ensurepip", "--upgrade"], capture=True).returncode == 0


def _check_python310() -> bool:
    m = re.search(r"Python (\d+)\.(\d+)", run([sys.executable, "--version"], capture=True).stdout or "")
    if not m:
        return False
    major, minor = int(m.group(1)), int(m.group(2))
    return (major, minor) >= (3, 10)


def install(quiet: bool = False) -> int:
    """Idempotent install. Returns 0 on success.

    Source checkout: venv + deps (stamp-checked), .env, migrations, static files,
    admin account — exactly setup.sh/setup.bat.
    Frozen exe: everything Django needs is in the bundle, so this becomes the
    first-run bootstrap only (.env, migrate, collectstatic, admin) run
    in-process — the same contract as packaging/windows/entry.py."""
    if FROZEN:
        return _frozen_install()

    py = VENV_PY
    # --- 1. virtualenv + dependencies ----------------------------------------
    if not py.exists():
        print("== Creating virtualenv ==")
        if not _check_python310():
            fail(f"need Python 3.10+ — found {run([sys.executable, '--version'], capture=True).stdout.strip() or 'unknown'}")
        run([sys.executable, "-m", "venv", ROOT / ".venv"])
    else:
        print("== Virtualenv already present ==")
    if not _ensure_pip(py):
        fail(f"no pip in venv and ensurepip failed — fix with:  {py} -m ensurepip --upgrade")

    stamp = DEPS_STAMP.read_text().strip() if DEPS_STAMP.exists() else ""
    req_hash = _req_hash()
    if not REQ_TXT.exists():
        fail("requirements.txt is missing from the project root.")
    if stamp != req_hash:
        vendor_dir = ROOT / "vendor"
        if vendor_dir.is_dir():
            # Offline install bundle (scripts/make-bundle.sh): wheels pre-downloaded.
            print("== Installing dependencies (offline bundle: vendor/) ==")
            rc = run([py, "-m", "pip", "install", "--no-index", "--find-links", vendor_dir,
                      "-r", REQ_TXT]).returncode
        else:
            print("== Installing dependencies ==")
            run([py, "-m", "pip", "install", "--upgrade", "pip"], capture=True)
            rc = run([py, "-m", "pip", "install", "-r", REQ_TXT]).returncode
        if rc != 0:
            fail("dependency install failed — see messages above.")
        DEPS_STAMP.write_text(req_hash + "\n")
    else:
        print("== Dependencies up to date ==")

    # --- 2. .env (generated once — never overwritten) -------------------------
    _write_env_if_missing()

    # --- 3. migrations + static files ------------------------------------------
    print("== Applying migrations ==")
    if run([py, "manage.py", "migrate", "--noinput"]).returncode != 0:
        fail("migrations failed — see messages above.")
    print("== Collecting static files ==")
    run([py, "manage.py", "collectstatic", "--noinput"], capture=True)

    # --- 4. admin account (only if none exists) ---------------------------------
    _ensure_admin_source(py)

    if not quiet and os.environ.get("TABULATION_SETUP_QUIET") != "1":
        print()
        print("Setup complete. Start the server with:  python3 launcher.py serve")
        print("(For auto-start on boot see RUNBOOK.md — systemd/NSSM service install.)")
    return 0


def _write_env_if_missing() -> None:
    """First-run .env generation — same contract as setup.sh (never overwrite)."""
    env_file = APP_DIR / ".env"
    if env_file.exists():
        print("== .env already present — left untouched ==")
        return
    print("== Generating .env ==")
    env_file.write_text(
        "\n".join([
            f"DJANGO_SECRET_KEY={secrets.token_urlsafe(50)}",
            "DJANGO_DEBUG=0",
            "DJANGO_ALLOWED_HOSTS=*",
            "",
        ]),
        encoding="utf-8",
    )
    print("   Created .env (random secret key, DEBUG=0). Edit it if needed.")


def _ensure_admin_source(py) -> None:
    """Create the `admin` superuser via manage.py if none exists (setup.sh step 4)."""
    code = ("from django.contrib.auth import get_user_model; "
            "print(get_user_model().objects.filter(is_superuser=True).exists())")
    r = run([py, "manage.py", "shell", "-c", code], capture=True)
    lines = (r.stdout or "").strip().splitlines()
    has_admin = r.returncode == 0 and bool(lines) and lines[-1].strip() == "True"
    if has_admin:
        print("== Admin account already exists ==")
        return
    print("== Creating admin account ==")
    admin_pass = secrets.token_urlsafe(6)
    env = dict(os.environ, DJANGO_SUPERUSER_PASSWORD=admin_pass)
    rc = run([py, "manage.py", "createsuperuser", "--noinput",
              "--username", "admin", "--email", "admin@localhost"],
             capture=True, env=env).returncode
    if rc != 0:
        err("could not create the admin account — see messages above.")
        return
    with open(APP_DIR / ".env", "a", encoding="utf-8") as fh:
        fh.write(f"ADMIN_INITIAL_PASSWORD={admin_pass}\n")
    print("   Username: admin")
    print(f"   Password: {admin_pass}")
    print("   (also saved in .env as ADMIN_INITIAL_PASSWORD — change it at /admin/)")


def _frozen_install() -> int:
    """First-run bootstrap inside a compiled bundle: no venv, everything Django
    needs is already in sys._MEIPASS. Mirrors packaging/windows/entry.py."""
    _write_env_if_missing()

    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    import django

    django.setup()
    from django.core.management import call_command

    print("[ok]   applying migrations")
    call_command("migrate", "--noinput", verbosity=0)
    print("[ok]   collecting static files")
    call_command("collectstatic", "--noinput", verbosity=0)

    from django.contrib.auth import get_user_model

    User = get_user_model()
    if User.objects.filter(is_superuser=True).exists():
        print("[ok]   admin account already exists")
        return 0
    password = secrets.token_urlsafe(6)
    User.objects.create_superuser(username="admin", email="admin@localhost", password=password)
    with open(APP_DIR / ".env", "a", encoding="utf-8") as fh:
        fh.write(f"ADMIN_INITIAL_PASSWORD={password}\n")
    print("[ok]   created admin account (change it at /admin/):")
    print("         username: admin")
    print(f"         password: {password}")
    return 0


# ---------------------------------------------------------------------------
# Serve + launch
# ---------------------------------------------------------------------------

def _banner() -> None:
    print()
    print("==============================================================")
    print(f" Tabulation App v{read_version()} is starting on port {PORT}")
    print("   Local:    http://127.0.0.1:%d/" % PORT)
    ip = lan_ip()
    if ip:
        print(f"   LAN:      http://{ip}:{PORT}/  <- judges connect here")
    print(" Stop with Ctrl+C")
    print("==============================================================")
    print()


def serve() -> int:
    """Port guard + banner + daphne. Source checkout serves via the venv's
    daphne (subprocess, same as TabulationApp.sh/.bat); a frozen exe serves
    in-process from the bundle — no interpreter or venv needed at runtime."""
    if port_in_use(PORT):
        err(f"something is already listening on port {PORT}.")
        print("The app may already be running — or a stale process owns the port.")
        hint = "netstat -ano | findstr :%d" % PORT if IS_WIN else "sudo ss -ltnp | grep :%d" % PORT
        print(f"Check with:  {hint}")
        return 1

    _banner()
    open_browser_later(PORT)

    if FROZEN:
        import logging

        logging.basicConfig(
            level=logging.INFO,
            format="{asctime} {levelname:<8} {name}: {message}",
            style="{",
        )
        from asgiref.compatibility import guarantee_single_callable
        from daphne.server import Server

        from config.asgi import application

        server = Server(
            application=guarantee_single_callable(application),
            endpoints=[f"tcp:{PORT}"],
        )
        try:
            server.run()  # blocks until the reactor stops
        except KeyboardInterrupt:
            print("\n[ok]   server stopped")
        return 0

    rc = run([VENV_PY, "-m", "daphne", "-b", "0.0.0.0", "-p", str(PORT),
              "config.asgi:application"]).returncode
    if rc != 0 and IS_WIN:
        # Double-clicked console: keep the window open so staff can read the crash.
        try:
            input("\n== Startup failed — press Enter to close this window... ==")
        except EOFError:
            pass
    return rc


def launch() -> int:
    """The default command: install (idempotent) -> firewall -> serve."""
    if install(quiet=True) != 0:
        return 1

    # Firewall — best-effort, never blocks startup (mirrors TabulationApp.sh/.bat).
    if IS_WIN:
        win_open_port()
    elif IS_LINUX:
        state = _fw_check_state()
        if state in ("nofirewall", "inactive"):
            pass  # no active firewall — nothing to manage, stay quiet
        elif run(["sudo", "-n", "tabulation-firewall", "setup"], capture=True).returncode == 0:
            pass  # passwordless helper already printed its confirmation
        else:
            print("NOTE: couldn't verify/adjust the firewall (needs root, one-time setup not done?).")
            print("      If judges can't reach this machine, run:")
            print("        python3 launcher.py setup-firewall-access   # one-time passwordless setup (sudo)")
            print(f"      then re-run this launcher (or: sudo python3 launcher.py firewall setup).")

    return serve()


# ---------------------------------------------------------------------------
# Update — git pull -> install -> service restart (update.sh / update.bat)
# ---------------------------------------------------------------------------

def _git(args, capture: bool = False):
    return run(["git", *args], capture=capture)


def update() -> int:
    if FROZEN:
        print("This is a compiled binary install — there is nothing to git-pull.")
        print("Update by downloading the new release zip and replacing the app folder")
        print("(your .env, db.sqlite3, staticfiles/ and media/ live next to the exe).")
        return 0

    if not have("git"):
        fail("git not found — update only works on a clone of the project.")
    if _git(["rev-parse", "--git-dir"], capture=True).returncode != 0:
        fail("this folder is not a git repository — update only works on a clone.\n"
             "       (Fresh install? Just run: python3 launcher.py)")

    print("== Checking for updates ==")
    ver_before = read_version()
    before = _git(["rev-parse", "HEAD"], capture=True).stdout.strip()
    if _git(["pull", "--ff-only"]).returncode != 0:
        print()
        err("could not fast-forward. Common causes:")
        print("  - local edits to tracked files (commit or stash them, then re-run)")
        print("  - the clone has diverged from origin")
        return 1
    after = _git(["rev-parse", "HEAD"], capture=True).stdout.strip()
    ver_after = read_version()

    if before == after:
        print(f"== Already up to date (v{ver_after}) ==")
    else:
        print("== Pulled new commits: ==")
        log = _git(["log", "--oneline", f"{before}..{after}"], capture=True).stdout or ""
        for line in log.splitlines():
            print(f"   {line}")
        if ver_before != ver_after:
            print(f"   Version: v{ver_before} -> v{ver_after}")

    if install(quiet=True) != 0:
        return 1
    _restart_service()

    print()
    print("Update complete.")
    return 0


def _restart_service() -> None:
    """Restart the installed service if there is one (systemd / NSSM)."""
    if IS_LINUX:
        if have("systemctl"):
            listed = run(["systemctl", "list-unit-files", "tabulation-app.service", "--no-legend"],
                         capture=True)
            if listed.returncode == 0 and listed.stdout.strip():
                if run(["sudo", "-n", "systemctl", "restart", "tabulation-app"]).returncode == 0:
                    print("== Restarted tabulation-app.service ==")
                    return
                print("NOTE: tabulation-app.service is installed but needs root to restart.")
                print("      Run:  sudo systemctl restart tabulation-app")
                return
        print("NOTE: no systemd service found — if the app is running via launcher.py,")
        print("      stop it (Ctrl+C) and start it again to pick up the update.")
    elif IS_WIN:
        svc = run(["sc", "query", "TabulationApp"], capture=True)
        if svc.returncode == 0:
            print()
            print("== Service 'TabulationApp' detected ==")
            if have("nssm") and run(["nssm", "restart", "TabulationApp"]).returncode == 0:
                print("   Restarted service 'TabulationApp' via nssm.")
                return
            print("   Restart it from an administrator prompt:  nssm restart TabulationApp")
            return
        print("NOTE: no Windows service found — if the app is running via launcher.py,")
        print("      close that window and start it again to pick up the update.")


# ---------------------------------------------------------------------------
# Status + post-event lockdown
# ---------------------------------------------------------------------------

def cmd_status() -> int:
    if IS_LINUX:
        return fw_status()  # prints listener + full ufw picture
    print(f"== Tabulation App status (port {PORT}) ==")
    if port_in_use(PORT):
        print(f"listener : something IS listening on :{PORT}")
    else:
        print(f"listener : nothing listening on :{PORT} (is the server running?)")
    if IS_WIN and have("powershell"):
        r = _win_powershell("status", capture=True)
        for line in (r.stdout or "").splitlines():
            print(f"firewall : {line}")
        return 0
    print("firewall : no firewall query available on this platform.")
    return 0


def cmd_close() -> int:
    if IS_LINUX:
        return fw_close()
    if IS_WIN and have("powershell"):
        if is_admin():
            return _win_powershell("close").returncode
        print("Requesting administrator rights...")
        if win_elevate("close"):
            print("A new (elevated) window just opened — it will show the result.")
            return 0
        err("could not start the elevated helper (UAC declined?).")
        return 1
    err("no firewall lockdown available on this platform.")
    return 1


# ---------------------------------------------------------------------------
# firewall <setup|close|status|check> [--dry-run]
# ---------------------------------------------------------------------------

def cmd_firewall(args: list) -> int:
    if not args or args[0] not in ("setup", "close", "status", "check"):
        err("usage: python3 launcher.py firewall <setup|close|status|check> [--dry-run]")
        return 2
    mode = args[0]
    dry = "--dry-run" in args[1:]

    if IS_LINUX:
        if mode == "setup":
            return fw_setup(dry=dry)
        if mode == "close":
            return fw_close(dry=dry)
        if mode == "status":
            return fw_status()
        return fw_check()  # unprivileged probe; --dry-run meaningless

    if not have("powershell"):
        err("the Windows firewall helper needs powershell.exe.")
        return 1
    if dry:
        err("--dry-run is Linux/ufw only — the Windows engine has no dry-run mode.")
        return 2
    if mode == "status":
        return _win_powershell("status").returncode
    # setup / close need elevation; self-elevate exactly like TabulationApp.bat.
    r = _win_powershell(mode, capture=True)
    if r.returncode == 0:
        print(r.stdout or "", end="")
        return 0
    print(f"Requesting administrator rights for 'firewall {mode}'...")
    if not win_elevate(mode):
        err("could not start the elevated helper (UAC declined?).")
        return 1
    # Re-query so THIS window shows the outcome.
    return _win_powershell("status").returncode


# ---------------------------------------------------------------------------
# setup-firewall-access — ONE-TIME root setup (Linux), port of
# scripts/setup-firewall-access.sh: a passwordless helper so launch() can
# manage ufw without prompting at event time.
# ---------------------------------------------------------------------------

def cmd_setup_firewall_access() -> int:
    if not IS_LINUX:
        err("setup-firewall-access is Linux-only (ufw). Windows manages its own")
        print("firewall via UAC — nothing to set up there.")
        return 1
    if not hasattr(os, "geteuid") or os.geteuid() != 0:
        fail("run with sudo so the grant targets your normal user:\n"
             "       sudo python3 launcher.py setup-firewall-access")
    target_user = os.environ.get("SUDO_USER") or ""
    if not target_user or target_user == "root":
        fail("run with sudo so the grant targets your normal user:\n"
             "       sudo python3 launcher.py setup-firewall-access")

    wrapper = Path("/usr/local/bin/tabulation-firewall")
    launcher_path = ROOT / "launcher.py"
    py = sys.executable or "/usr/bin/python3"
    wrapper.write_text(
        "#!/bin/sh\n"
        "# Installed by 'launcher.py setup-firewall-access' — do not edit; the logic\n"
        f"# lives in the repo so updates flow through: {launcher_path}\n"
        f'exec "{py}" "{launcher_path}" firewall "$@"\n',
        encoding="utf-8",
    )
    wrapper.chmod(0o755)
    print(f"installed: {wrapper} -> {launcher_path}")

    sudoers = Path("/etc/sudoers.d/90-tabulation-firewall")
    sudoers.write_text(
        "# Tabulation App firewall helper — one-time setup via 'launcher.py setup-firewall-access'\n"
        f"{target_user} ALL=(root) NOPASSWD: \\\n"
        f"    {wrapper} setup, {wrapper} setup --dry-run, \\\n"
        f"    {wrapper} close, {wrapper} close --dry-run, \\\n"
        f"    {wrapper} status, {wrapper} status --dry-run\n",
        encoding="utf-8",
    )
    sudoers.chmod(0o440)

    # Validate before trusting it (same contract as the shell script).
    if have("visudo") and run(["visudo", "-cf", str(sudoers)], capture=True).returncode != 0:
        sudoers.unlink()
        err("sudoers validation FAILED — removed the drop-in; nothing changed.")
        return 1
    print(f"ok: sudoers validated ({target_user} may run '{wrapper}' without password)")

    print()
    print(f"The launcher will now open port {PORT} automatically on startup")
    print("(scoped to this machine's LAN subnet(s); override: TABULATION_FIREWALL_CIDR=<net/bits>).")
    print("Post-event lockdown:  python3 launcher.py close")
    return 0


# ---------------------------------------------------------------------------
# Command dispatch
# ---------------------------------------------------------------------------

USAGE = """\
usage: python3 launcher.py [command]

Commands (default with no argument: launch):
  (none)                 launch everything: install -> firewall -> serve daphne
  install                idempotent install only (no serve)
  update                 git pull --ff-only -> install -> restart service
  serve                  port guard + banner + daphne only (services / installed boxes)
  status                 firewall + listener status for the port
  close                  post-event lockdown: remove every inbound allow rule
  firewall <cmd>         setup | close | status | check   [--dry-run]
  setup-firewall-access  ONE-TIME (Linux, sudo): passwordless root helper so
                         launch can manage ufw without prompting

Environment:
  TABULATION_PORT=<port>              override the event port (default 2105)
  TABULATION_FIREWALL_CIDR=<net/bits> widen firewall scope deliberately
  TABULATION_SETUP_QUIET=1            suppress install's closing summary
"""


def main(argv=None) -> int:
    sys.stdout.reconfigure(line_buffering=True)
    args = list(sys.argv[1:] if argv is None else argv)
    cmd = args[0] if args else ""

    if cmd in ("", "launch"):
        return launch()
    if cmd == "install":
        return install()
    if cmd == "update":
        return update()
    if cmd == "serve":
        return serve()
    if cmd == "status":
        return cmd_status()
    if cmd == "close":
        return cmd_close()
    if cmd == "firewall":
        return cmd_firewall(args[1:])
    if cmd == "setup-firewall-access":
        return cmd_setup_firewall_access()
    if cmd in ("-h", "--help", "help"):
        print(USAGE)
        return 0

    err(f"unknown command: {cmd}")
    print(USAGE, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
