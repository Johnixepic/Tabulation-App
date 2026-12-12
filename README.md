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
* Live leaderboard pushed to every device over WebSockets, backed by an always-on HTTP
  freshness poll with an honest live/stale status chip and fast recovery from
  sleep/network drops.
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
* Brandable UI: event name, slogan, logo, and a theme manager — saved color themes you create,
  edit, and apply to the whole event with one click (Event Settings).
* CSV score export, a confirmed score-reset action, and a post-event archive command
  (`archive_event`: read-only JSON + CSV snapshot incl. final standings).
* Judge progress matrix (`/manage/progress/`) and a newest-first activity feed (`/manage/activity/`).
* Round lock/unlock safeguards: POST-only with explicit actions and a confirmation before unlocking.
* LAN firewall helper (`scripts/firewall.sh`): opens TCP 2105 scoped to the server's own subnet,
  replaces stale rules, and locks the port down after the event.

**Offline & self-contained**
* Zero external CDNs: bundled Inter font and icon subset; the frontend is LAN-safe offline.
* Responsive layout (phone/tablet/desktop); plain HTTP on a LAN with no internet needed.
* Optional MCP server for AI-driven branding/theme customization.

## Credentials & security

The app ships **no published credentials**:

* First run (`./TabulationApp.sh`, via `setup.sh`) creates the `admin` account with a **random
  password printed once** to the console (also saved as `ADMIN_INITIAL_PASSWORD` in the gitignored
  `.env`). Write it down, then change it before show day.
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

* Python 3.10+ on the server (developed and tested on Arch Linux).
* Django + Channels (installed from `requirements.txt`).

## Run locally (no internet needed at runtime)

```bash
python -m venv .venv && source .venv/bin/activate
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

## Setup & run

**What we offer right now is the Linux/macOS launcher.** One command does everything:

```bash
./TabulationApp.sh
```

On first run it (idempotently, via `setup.sh`):

1. Creates `.venv` and installs dependencies.
2. Generates `.env` with a random secret key.
3. Runs migrations and collects static files.
4. Creates the `admin` account — **the random password is printed once** in the console output
   (also saved as `ADMIN_INITIAL_PASSWORD` in `.env`). Write it down, then change it before show day.

Then it ensures the firewall allows TCP 2105 for your LAN subnet and starts the server with
daphne (HTTP + WebSocket) on **port 2105**. Open `http://<your-LAN-IP>:2105/` from any device
on the network. Stop the app with Ctrl+C.

Re-running is safe: it skips what's already installed and just serves again. To update after a
`git pull`, run `./TabulationApp.sh` once more. If something already listens on port 2105, the
launcher refuses to start instead of stacking servers.

**Windows:** batch equivalents (`setup.bat`, `TabulationApp.bat`) exist in the repo but have not
been verified on real hardware yet — use Linux/WSL for now. A packaged Windows binary is not
offered at this time.

For unattended boot (no terminal window), use systemd — see `RUNBOOK.md`.

## Auto-start on boot

For event day you usually want the app running without a terminal window. On Linux, a small
systemd unit runs the same command (`daphne -b 0.0.0.0 -p 2105 config.asgi:application` from the
project directory using the venv Python); see `RUNBOOK.md` for the unit file and setup steps.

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
scripts/        firewall helpers; offline bundle builder
setup.sh        idempotent installer (invoked by TabulationApp.sh)
update.sh       fast-forward update + service restart
MANUAL.md       user manual (event staff)
RUNBOOK.md      operations runbook
AGENTS.md       agent & contributor handbook
VERSION         release version (single source of truth)
docs/           architecture, API, schema, deployment, setup
requirements.txt
manage.py
```
