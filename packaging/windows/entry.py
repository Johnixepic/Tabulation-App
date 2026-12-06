"""Entry point for the packaged binary (PyInstaller one-dir build).

Mirrors what setup.sh + TabulationApp.sh do on a source checkout, so the exe is
a true one-shot appliance — double-click it and the server is up:

  1. Work out where writable user data lives (next to the exe; falls back to
     %LOCALAPPDATA%\\TabulationApp when that directory is read-only).
  2. Generate .env on first run (random secret key, DEBUG=0) — never overwrite.
  3. django.setup(), then migrate + collectstatic.
  4. Create the initial `admin` account if no superuser exists (random password,
     printed once and also appended to .env as ADMIN_INITIAL_PASSWORD).
  5. Print a LAN-IP banner with the URLs staff need.
  6. Serve HTTP + WebSocket with daphne on TABULATION_PORT (default 2105).

config/settings.py honours the TABULATION_APP_DIR / TABULATION_BUNDLE_DIR env
vars exported here; this module is also used by the Linux smoke build, so it
must stay platform-neutral (stdlib only until django/daphne import below).
"""

import os
import secrets
import socket
import sys
from pathlib import Path

# autobahn's optional C accelerator (_nvx_*.so, bundled by PyInstaller from the
# build machine) reads .c sources at import time — those don't exist in a frozen
# bundle and end-user machines must not compile anything at runtime. Force the
# pure-Python WebSocket codecs (plenty fast for LAN board traffic). Must be set
# before daphne/channels import autobahn.
os.environ.setdefault("AUTOBAHN_USE_NVX", "0")

APP_NAME = "Tabulation App"
DEFAULT_PORT = "2105"  # fixed event port — see AGENTS.md / RUNBOOK.md


def _bundle_dir() -> Path:
    """Read-only code tree shipped inside the bundle (templates, static, VERSION)."""
    meipass = getattr(sys, "_MEIPASS", None)  # set by PyInstaller at runtime
    if meipass:
        return Path(meipass)
    # Source checkout / smoke build: packaging/windows/entry.py → repo root.
    return Path(__file__).resolve().parent.parent


def _app_dir() -> Path:
    """Writable directory for .env, db.sqlite3, staticfiles/ and media/."""
    override = os.environ.get("TABULATION_APP_DIR")
    if override:
        return Path(override)
    exe_dir = Path(sys.executable).resolve().parent
    probe = exe_dir / ".tabulation-write-test"
    try:
        probe.touch()
        probe.unlink()
        return exe_dir
    except OSError:
        # Read-only location (e.g. installed under Program Files): keep user data
        # in the per-user app-data folder instead so migrations/uploads still work.
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "TabulationApp"
        base.mkdir(parents=True, exist_ok=True)
        print(f"[warn] {exe_dir} is not writable — user data goes to {base}")
        return base


def _write_env_if_missing(app_dir: Path) -> None:
    """First-run .env generation — same contract as setup.sh (never overwrite)."""
    env_file = app_dir / ".env"
    if env_file.exists():
        return
    env_file.write_text(
        "\n".join(
            [
                f"DJANGO_SECRET_KEY={secrets.token_urlsafe(50)}",
                "DJANGO_DEBUG=0",
                "DJANGO_ALLOWED_HOSTS=*",
                "",
            ]
        ),
        encoding="utf-8",
    )
    print(f"[ok]   created {env_file} (random secret key, DEBUG=0)")


def _ensure_admin(app_dir: Path) -> None:
    """Create the initial admin superuser if none exists (mirrors setup.sh step 4)."""
    from django.contrib.auth import get_user_model

    User = get_user_model()
    if User.objects.filter(is_superuser=True).exists():
        return
    password = secrets.token_urlsafe(6)
    User.objects.create_superuser(username="admin", email="admin@localhost", password=password)
    with open(app_dir / ".env", "a", encoding="utf-8") as fh:
        fh.write(f"ADMIN_INITIAL_PASSWORD={password}\n")
    print("[ok]   created admin account (change it at /admin/):")
    print(f"         username: admin")
    print(f"         password: {password}")


def _lan_ips() -> list[str]:
    """Best-effort list of this machine's non-loopback IPv4 addresses."""
    ips = set()
    try:
        # A UDP "connect" sends no packets; it just makes the OS pick the source
        # address for the default route.
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.connect(("192.168.255.255", 1))
            ips.add(s.getsockname()[0])
        finally:
            s.close()
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ips.add(info[4][0])
    except socket.gaierror:
        pass
    return sorted(ip for ip in ips if not ip.startswith("127."))


def _banner(app_dir: Path) -> None:
    bundle = _bundle_dir()
    try:
        version = (bundle / "VERSION").read_text(encoding="utf-8").strip() or "dev"
    except OSError:
        version = "dev"
    port = os.environ.get("TABULATION_PORT", DEFAULT_PORT)

    print()
    print(f"  {APP_NAME} v{version}")
    print(f"  data dir : {app_dir}")
    ips = _lan_ips()
    if ips:
        for ip in ips:
            print(f"  open on    http://{ip}:{port}/")
    else:
        print(f"  open on    http://localhost:{port}/")
    print("  (judges and admin screens; press Ctrl+C to stop)")
    print()


def _serve() -> int:
    import logging

    logging.basicConfig(
        level=logging.INFO,
        format="{asctime} {levelname:<8} {name}: {message}",
        style="{",
    )

    from asgiref.compatibility import guarantee_single_callable
    from daphne.server import Server

    from config.asgi import application

    port = os.environ.get("TABULATION_PORT", DEFAULT_PORT)
    server = Server(
        application=guarantee_single_callable(application),
        endpoints=[f"tcp:{port}"],
    )
    try:
        server.run()  # blocks until the reactor stops
    except KeyboardInterrupt:
        print("\n[ok]   server stopped")
    return 0


def main() -> int:
    # Live console output even when stdout is redirected (block-buffered by
    # default) — staff must see the admin password and banner as they happen.
    sys.stdout.reconfigure(line_buffering=True)

    app_dir = _app_dir()
    os.environ["TABULATION_APP_DIR"] = str(app_dir)
    os.environ.setdefault("TABULATION_BUNDLE_DIR", str(_bundle_dir()))

    _write_env_if_missing(app_dir)

    import django

    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    django.setup()

    from django.core.management import call_command

    print("[ok]   applying migrations")
    call_command("migrate", "--noinput", verbosity=0)
    print("[ok]   collecting static files")
    call_command("collectstatic", "--noinput", verbosity=0)

    _ensure_admin(app_dir)
    _banner(app_dir)
    return _serve()


if __name__ == "__main__":
    sys.exit(main())