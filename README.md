# Local Tabulation — Pageant Scoring App

A **LAN-hosted Django app** for real-time pageant scoring. Judges on the same network
enter scores from their phones/laptops; a live leaderboard ranks candidates instantly.
No internet is required at runtime.

## Features
* 5 configurable rounds (defaults: Talent, Production, Interview, Swimsuit, Gown).
* Scoring rule: each round score = mean of valid judge inputs; grand total = sum of the five
  round averages; candidates ranked descending (tie-break by candidate number).
* Hybrid roles: admin (full control) + judge (score entry), identified by authenticated account.
* Live leaderboard pushed to every device over WebSockets (staff + anonymous public screens; judge accounts never see standings; polling fallback).
* Free-score edits with submit confirmation and an audit trail (who changed what, when).
* Brandable UI — name, slogan, logo, and a live-recoloring color palette (**Event Settings**, admin).
* **Personal settings** for every account (`/settings/`): Programmers Guild light theme (default)
  or Midnight dark theme, plus Normal/Large text size. Saved per account, applied on every device.
* Self-contained frontend — bundled Inter font, zero external CDNs, LAN-safe offline.
* CSV score export and a confirmed score-reset action (admin).
* Judge progress matrix (`/manage/progress/`): per judge × round coverage of active candidates.
* Score activity feed (`/manage/activity/`): newest-first audit trail with new/edited badges.
* Printable final results page (`/results/`): top-3 podium + full ranked table, print-ready.
* Round lock/unlock safeguards: POST-only with explicit actions and a confirmation before unlocking.
* Resilient live board: auto-recovers from sleep/network drops (visibility + online hooks, polling fallback).
* Post-event archive command (`archive_event`): read-only JSON + CSV snapshot incl. final standings.
* Optional MCP server for AI-driven branding/theme customization.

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
python manage.py runserver 0.0.0.0:8080
```

Open `http://localhost:8080/` (or `http://<your-LAN-IP>:8080/` from another device).

For production use daphne instead of runserver:

```bash
python -m daphne -b 0.0.0.0 -p 8080 config.asgi:application
```

## One-shot launchers

Easiest way to start everything (venv bootstrap if missing → migrate → collectstatic → daphne on 8080):

* Windows: double-click `TabulationApp.bat`
* Linux / macOS: `./TabulationApp.sh`

Both refuse to start if port 8080 is already taken. Stop the app with Ctrl+C (or close the window).
For unattended boot use NSSM (Windows) or systemd (Linux) — see `RUNBOOK.md`.

## Test accounts (setup only)
During initial setup the app ships with `admin` / `admin123` and `judgeone` / `judge123`.
Change these passwords before show day via Django admin → Users.

## Auto-start on boot
* Windows: wrap `daphne -b 0.0.0.0 -p 8080 config.asgi:application` in an NSSM service
  pointing at your venv Python.
* Linux (Arch): a small systemd unit running the same command — see `RUNBOOK.md`.

## Data storage note
SQLite uses WAL mode (concurrent readers + writer). Keep `db.sqlite3` on the server's local
disk — never over NFS/SMB / network share, or writes can be silently lost or corrupted.

## Live board visibility
By default only logged-in staff see the live board. An admin can toggle public access in
Event Settings (or via the MCP tool `set_board_public`), e.g. for an auditorium display — but that
flag only opens the board to **anonymous** devices; judge accounts are always blocked from
standings (`/board/`, `/results/`, the JSON feed, and the WebSocket group).

## Optional: AI branding server (MCP)
Run alongside Django to let an AI agent customize branding/theme:

```bash
python -m mcp_server.run
```
Tools exposed: `get_settings`, `set_pageant`, `set_palette`, `update_logo`, `set_board_public`.
(Requires the `fastmcp` package.) Security note: this process has full DB access — keep it on a
trusted LAN and restrict who can launch it.

## Project layout
```
config/         ASGI/WSGI/settings/URLs
tabapp/         models, views, services, admin, WebSocket consumer,
                templates, static (CSS + bundled Inter font), templatetags, tests
mcp_server/     branding MCP server
MANUAL.md       user manual (event staff)
RUNBOOK.md      operations runbook
docs/           architecture, API, schema, deployment, setup
requirements.txt
manage.py
```
