# Tabulation App — Runbook

Operational procedures for running, maintaining, and recovering the pageant tabulation app.
Read this before any deployment or incident response.

---

## Pre-Event Checklist (P0-3 LAN Integration Test)

Run these steps on the actual Windows server **before** pageant day:

### 1. Provision the server

```powershell
# Check Python version
python --version   # must be 3.10+

# Check SQLite version (must support WAL — 3.7.x+)
python -c "import sqlite3; print(sqlite3.sqlite_version)"

# Create and activate venv
python -m venv .venv
.venv\Scripts\activate.ps1
pip install -r requirements.txt
```

### 2. Generate production secrets

```powershell
python -c "from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())"
# Copy output and create .env:
# DJANGO_SECRET_KEY=<output>
# DJANGO_DEBUG=0
# DJANGO_ALLOWED_HOSTS=<SERVER-LAN-IP>,127.0.0.1
```

### 3. Initialize the database

```powershell
python manage.py migrate
python manage.py createsuperuser   # admin account
```

### 4. Configure the pageant (admin login)

Open `http://<SERVER-LAN-IP>:2026/admin/`:

1. **Brand** — set pageant name, slogan, upload logo, choose palette colors.
2. **Candidates** — add all contestants with numbers and names.
3. **Rounds** — create 5 rounds (Talent, Production, Interview, Swimsuit, Gown) with correct max scores.
4. **Judges** — create judge accounts (username + password) and corresponding Judge records.
5. **Users** — set each judge user\'s role to `judge`; set admin user\'s role to `admin`.

### 5. LAN connectivity test

From a tablet/phone on the same WiFi:

1. Open `http://<SERVER-LAN-IP>:2026/login/`
2. Log in as a judge → verify score_home page renders correctly.
3. Submit scores for one round → verify redirect with success message.
4. Open `http://<SERVER-LAN-IP>:2026/board/` from a second device (staff) → verify leaderboard shows submitted scores.
5. Verify the board updates in real-time when a judge submits (check the "live" indicator).
6. Lock a round via admin → verify judge is redirected away and API returns 400.
7. Unlock the round → verify judge can score again.
8. Test on **both** Chrome/Edge (Windows tablet) and Safari/Chrome (iPad).

### 6. Known failure modes to watch for

| Symptom | Cause | Fix |
|---------|-------|-----|
| WebSocket fails to connect | Corporate firewall blocking ws:// | Check network; try HTTP instead of HTTPS on LAN |
| "database is locked" errors | SQLite WAL not enabled or old sqlite3 version | Verify `sqlite_version >= 3.7`; check `init_command` in settings.py |
| Static files missing | `collectstatic` not run | `python manage.py collectstatic --noinput` |
| Board shows "Loading…" forever | WebSocket auth failure (unauthenticated) | Ensure viewer is logged in; check consumer auth guard |
| Scores not appearing on board | Round is finalized (locked) | Unlock round via admin, or submit to an open round |

---

## Startup Procedure

```powershell
# On the server:
cd "C:\Path\To\Tabulation App"
.venv\Scripts\activate.ps1
python manage.py runserver 0.0.0.0:2026
```

### Windows service (NSSM) — for unattended boot

```powershell
nssm install TabulationApp "C:\Path\To\.venv\Scripts\python.exe" "-m manage.py runserver 0.0.0.0:2026"
nssm start TabulationApp
```

### Linux (systemd) — fallback

```ini
# /etc/systemd/system/tabulation-app.service
[Unit]
Description=Tabulation App
After=network.target

[Service]
WorkingDirectory=/path/to/Tabulation\ App
ExecStart=/path/to/Tabulation\ App/.venv/bin/python manage.py runserver 0.0.0.0:2026
User=www-data
Restart=always

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl enable tabulation-app
sudo systemctl start tabulation-app
```

---

## Backup Procedure

The SQLite file is the single source of truth. Back it up **before** and **after** every event.

```powershell
# Before event
copy db.sqlite3 db.sqlite3.bak.%date:~-4%%date:~4,2%%date:~7,2%.sqlite3

# After event (with results)
copy db.sqlite3 db.sqlite3.post-event.%date:~-4%%date:~4,2%%date:~7,2%.sqlite3
```

For long events, run a mid-event backup:

```powershell
copy db.sqlite3 db.sqlite3.mid-event.sqlite3
```

---

## Data Export (CSV) — When Implemented

Once P0-13 is complete:

1. Log in as admin.
2. Navigate to `/admin/export/`.
3. Download CSV with columns: candidate number, name, then one column per round (avg score).
4. Empty cells = no score submitted for that round.

---

## Incident Response

### Scores are wrong / need to be cleared mid-event

> **Feature P0-14 (Reset all scores button) is not yet implemented.**
> Workaround: log into Django admin → Score model → select all → delete.
> This cannot be undone — confirm before deleting.

### Server crashes / database corrupts

1. Stop the server.
2. Restore from backup: `copy db.sqlite3.bak.* db.sqlite3`
3. Restart the server.
4. If no backup exists, contact the developer — SQLite recovery tools may help.

### A judge can\'t log in

1. Check admin → Users → verify the user is active and has the correct role.
2. Check admin → Judge model → verify the Judge record exists with matching email.
3. If the judge forgot their password, reset it via admin (set a temporary password).

### Live board not updating

1. Check the "live" indicator in the top-right corner.
2. If it says "waiting", no scores have been submitted yet — that\'s normal.
3. If scores exist but board isn\'t updating, check WebSocket connection:
   - Open browser DevTools → Network tab → WS filter.
   - Verify the connection to `ws://<server>:2026/ws/board/` is open.
   - If closed, re-login (WebSocket auth requires an authenticated session).

### Brand changes not reflecting

1. CSS variables are live — no restart needed.
2. If palette isn\'t updating: hard refresh the page (Ctrl+Shift+R).
3. If logo isn\'t showing: check that `brand.logo` is set in admin and the file exists in `media/brand/`.

---

## Maintenance Tasks

| Task | Frequency | Command |
|------|-----------|---------|
| Backup db.sqlite3 | Before & after every event | `copy db.sqlite3 db.sqlite3.bak.*.sqlite3` |
| Check SQLite version | Once per server setup | `python -c "import sqlite3; print(sqlite3.sqlite_version)"` |
| Review score audit trail | After every event | Admin → Score model → sort by edited_at |
| Clear old sessions (if needed) | Monthly | `python manage.py clearsessions` |

---

## Rollback Procedure

If a code change breaks the app:

1. Stop the server.
2. Restore from git: `git checkout <previous-commit> -- .`
3. Restore database from backup if migrations were run.
4. Restart the server.

---

## Contact / Support

- Codebase review and bug history: `CODEBASE_REVIEW.md`
- Architecture decisions: `.scratch/tabulation-app/map.md` and `issues/`
- Missing features: `MISSING_FEATURES.md`
- Design spec: `DESIGN_SPEC.md`
