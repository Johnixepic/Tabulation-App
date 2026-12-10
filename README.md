# Local Tabulation: Pageant Scoring App

A **LAN-hosted Django app** for real-time pageant scoring. Judges on the same network
enter scores from their phones/laptops; a live leaderboard ranks candidates instantly.
No internet is required at runtime.

## Features

**Scoring & ranking**
* Configurable scoring rounds (defaults: Production Number, Talent, Interview, Swimsuit,
  Evening Gown). Each round score = mean of judge inputs; grand total = sum of round averages;
  candidates ranked descending, tie-break by candidate number.
* Free-score edits with submit confirmation and a full audit trail (who changed what, when).
* Optional **two-stage competition** (Prelims → Finals): the top N advance, an optional
  carryover % folds prelim totals into the finals ranking, and a winners page announces the
  crown. Opt-in per event — most events run a single stage.
* Best-per-round and best-total highlighting on the board and results sheet; top-3 medal tints.

**Live board & results**
* Live leaderboard pushed to every device over WebSockets, with polling fallback and fast
  recovery from sleep/network drops.
* Anonymous public screens (auditorium displays) via a visibility toggle; authenticated judge
  accounts are always blocked from standings.
* Printable final results (`/results/`): top-3 podium + full ranked table, print-ready.
* Device connection page (`/connect/`): the login URL with a copy button, for judges' phones.

**Accounts & access**
* Hybrid roles: **admin** (full staff control) + **judge** (score entry), named authenticated
  accounts — every score is attributable.
* **Multiple admins**: create extra staff operators from the app UI; no server console needed.
* Per-account personal settings (`/settings/`): 18 themes in nine light/dark families with a
  one-click dark toggle, plus Normal/Large text size. Saved per account, applied on every device.
* Staff self-service password change; admin-managed judge password resets (typed or
  auto-generated, shown once).

**Event tooling**
* Brandable UI: event name, slogan, logo, and a live-recoloring color palette (Event Settings).
* CSV score export, a confirmed score-reset action, and a post-event archive command
  (`archive_event`: read-only JSON + CSV snapshot incl. final standings).
* Judge progress matrix (`/manage/progress/`) and a newest-first activity feed (`/manage/activity/`).
* Round lock/unlock safeguards: POST-only with explicit actions and a confirmation before unlocking.
* LAN firewall helper (`scripts/firewall.sh` / `scripts/windows/firewall.ps1`): opens TCP 2105
  scoped to the server's own subnet, replaces stale rules, and locks the port down after the event.

**Offline & self-contained**
* Zero external CDNs: bundled Inter font and icon subset; the frontend is LAN-safe offline.
* Responsive layout (phone/tablet/desktop); plain HTTP on a LAN with no internet needed.
* Optional MCP server for AI-driven branding/theme customization.

## Credentials & security

The app ships **no published credentials**:

* First run (`setup.sh`, the launchers, or the Windows binary) creates the `admin` account with
  a **random password printed once** to the console (also saved as `ADMIN_INITIAL_PASSWORD` in
  the gitignored `.env`). Write it down, then change it before show day.
* Judge accounts get their initial password from whoever creates them — the Judges page or
  `seed_event --judge-password <pw>`. Forgotten passwords are reset by an admin from
  **Judges → Reset** (blank field auto-generates a readable one, shown once).
* **Rotate every account's password before the event** — see RUNBOOK §4.

## Documentation

| Document | Audience | Purpose |
|----------|----------|---------|
| [MANUAL.md](MANUAL.md) | Event staff | User manual: login, scoring, finalizing, export, themes |
| [RUNBOOK.md](RUNBOOK.md) | Operator | Deployment, auto-start, pre-event checklist, incident response |
| [AGENTS.md](AGENTS.md) | AI agents / contributors | Canonical navigation + development conventions |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Developer | System design |
| [docs/API.md](docs/API.md) | Developer | HTTP + WebSocket endpoints |
| [docs/DATABASE_SCHEMA.md](docs/DATABASE_SCHEMA.md) | Developer | Model reference |
| [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) | Operator | Server deployment details |
| [docs/SETUP.md](docs/SETUP.md) | Operator | First-run setup |

## Requirements

* Python 3.10+ on the server (Windows, Arch/Linux, etc.).
* Django + Channels (installed from `requirements.txt`).

## Run locally (no internet needed at runtime)

```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver 0.0.0.0:2105
```

Open `http://localhost:2105/` (or `http://<your-LAN-IP>:2105/` from another device).

For production use daphne instead of runserver:

```bash
python -m daphne -b 0.0.0.0 -p 2105 config.asgi:application
```

## One-shot launchers, install & update

Easiest way to start everything (venv bootstrap if missing → migrate → collectstatic → daphne on 2105):

* Windows: double-click `TabulationApp.bat`
* Linux / macOS: `./TabulationApp.sh`

Both refuse to start if port 2105 is already taken. Stop the app with Ctrl+C (or close the window).
For unattended boot use NSSM (Windows) or systemd (Linux); see `RUNBOOK.md`.

Idempotent install/update scripts handle the boring parts: `setup.sh` / `setup.bat`
(venv → deps → `.env` → migrate → collectstatic → admin account with a random password) and
`update.sh` / `update.bat` (fast-forward pull → setup → service restart).

## Windows binary (no Python install needed)

Every GitHub Release also ships **`TabulationApp-<VERSION>-windows-x64.zip`**, a self-contained
appliance build (PyInstaller, one-dir). Unzip anywhere on a Windows 10/11 x64 machine and
double-click `TabulationApp.exe`:

* First run creates `.env` (random secret key), migrates the database, collects static files and
  creates the `admin` account; **the random password is printed in the console window** (also
  saved as `ADMIN_INITIAL_PASSWORD` in `.env`). Change it before show day.
* User data (`.env`, `db.sqlite3`, `staticfiles/`, `media/`) lives next to the exe; if that folder
  is read-only it falls back to `%LOCALAPPDATA%\TabulationApp`.
* Serves HTTP + WebSocket on port **2105**; stop with Ctrl+C or by closing the window.
* Firewall: allow TCP 2105 for your LAN subnet once (Windows Defender Firewall → inbound rule),
  see `RUNBOOK.md`; the binary does not touch firewall rules itself.

A second release asset, `TabulationLauncher-<VERSION>-windows-x64.zip`, packages `launcher.py`:
one exe covering install / update / serve / status / close / firewall.

The zips are built and smoke-run on a real Windows runner during every release (see
`.github/workflows/release.yml`); local rebuilds: `bash scripts/build-windows-binary.sh`.

## Auto-start on boot

* Windows: wrap `daphne -b 0.0.0.0 -p 2105 config.asgi:application` in an NSSM service
  pointing at your venv Python.
* Linux (Arch): a small systemd unit running the same command; see `RUNBOOK.md`.

## Data storage note

SQLite uses WAL mode (concurrent readers + writer). Keep `db.sqlite3` on the server's local
disk, never over NFS/SMB / network share, or writes can be silently lost or corrupted.

## Live board visibility

By default only logged-in staff see the live board. An admin can toggle public access in
Event Settings (or via the MCP tool `set_board_public`), e.g. for an auditorium display, but that
flag only opens the board to **anonymous** devices; judge accounts are always blocked from
standings (`/board/`, `/results/`, the JSON feed, and the WebSocket group).

## Optional: AI branding server (MCP)

Run alongside Django to let an AI agent customize branding/theme:

```bash
python -m mcp_server.run
```

Tools exposed: `get_settings`, `set_pageant`, `set_palette`, `update_logo`, `set_board_public`.
(Requires the `fastmcp` package.) Security note: this process has full DB access; keep it on a
trusted LAN and restrict who can launch it.

## Project layout

```
config/         ASGI/WSGI/settings/URLs
tabapp/         models, views, services, admin, WebSocket consumer, templates,
                static (CSS + bundled fonts), templatetags, tests, management commands
mcp_server/     branding MCP server (optional)
packaging/      PyInstaller specs + frozen-binary bootstrap (Windows)
scripts/        firewall helpers; offline bundle + Windows binary builders
launcher.py     all-in-one entry: install / update / serve / status / close / firewall
MANUAL.md       user manual (event staff)
RUNBOOK.md      operations runbook
AGENTS.md       agent & contributor handbook
VERSION         release version (single source of truth)
docs/           architecture, API, schema, deployment, setup
requirements.txt
manage.py
```
