# Local Tabulation — Pageant Scoring App

A **LAN-hosted Django app** for scoring pageants in real time. Judges on the same network
enter scores on their phones/laptops; a live board ranks candidates instantly. No internet is
required at runtime.

## Features
* 5 configurable rounds (defaults: Talent, Production, Interview, Swimsuit, Gown).
* Scoring rule: each round score = mean of valid judge inputs; grand total = sum of the five
  round averages; candidates ranked descending.
* Hybrid roles: admin (full control) + judge (score entry), identified by authenticated account.
* Live leaderboard pushed to every device over WebSockets (staff-only by default; can be made public on LAN).
* Free-score edits with submit confirmation and an audit trail (who changed what, when).
* Brandable UI — name, slogan, logo, and a live-recoloring color palette.
* Optional MCP server for AI-driven branding/theme customization.

## Requirements
* Python 3.10+ on the server (Windows, Arch/Linux, etc.).
* Django + Channels (installed from `requirements.txt`).

## Run locally (no internet needed at runtime)

```powershell          # Windows
python -m venv .venv
.venv\Scripts\activate.ps1
pip install -r requirements.txt
python manage.py makemigrations
python manage.py migrate
python manage.py createsuperuser
# then, on the server machine (use its LAN IP so tablets can reach it):
python manage.py runserver 0.0.0.0:2026
```

```bash                 # Arch / Linux server
python3 -m venv .venv
.venv/bin/activate
pip install -r requirements.txt
python manage.py makemigrations
python manage.py migrate
python manage.py createsuperuser
# then, on the server machine (use its LAN IP so tablets can reach it):
python manage.py runserver 0.0.0.0:2026
```

Open `http://<SERVER-LAN-IP>:2026/` from any device on the same network.

## Auto-start on boot
* Windows: wrap `runserver 0.0.0.0:2026` in an NSSM service pointing at your venv Python.
* Linux (Arch): a small systemd unit that runs the same command as a user or system service.

## Data storage note
SQLite uses WAL mode (concurrent readers + writer). Keep `db.sqlite3` on the server's local
disk — never over NFS/SMB / network share, or writes can be silently lost or corrupted.

## Live board visibility
By default only logged-in staff see the live board. An admin can toggle public LAN access in
admin (or via the MCP tool `set_board_public`), e.g. for an auditorium display.

## Optional: AI branding server (MCP)
Run alongside Django to let an AI agent customize branding/theme:

```powershell
python -m mcp_server.run
```
Tools exposed: `get_settings`, `set_pageant`, `set_palette`, `update_logo`, `set_board_public`.
(Requires the `fastmcp` package.) Security note: this process has full DB access — keep it on a
trusted LAN and restrict who can launch it.

## Set up your GitHub repo (do this when you have internet)

1. On github.com create a new empty repo, e.g. `your-user/tabulation-app`.
2. In this project folder run:

```powershell
git remote add origin https://github.com/your-user/tabulation-app.git
git push -u origin main
```

The local repo already contains the full history and a `.gitignore` (skips `.venv`, `db.sqlite3`, `media/`, etc.).

## Project layout
```
config/		ASGI/WSGI/settings/URLs
tabapp/		models, views, services, admin, WebSocket consumer,
templates, static (CSS), templatetags
mcp_server/	branding MCP server (Option A)
requirements.txt
manage.py
```
