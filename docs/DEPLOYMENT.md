# Tabulation App: Deployment Guide

> **Note:** `RUNBOOK.md` is the authoritative, up-to-date deployment document
> (auto-start services, event-night checklist, firewall automation). This guide
> covers the manual deployment path in more detail.

## Deployment Overview

The Tabulation App is designed for **LAN-based deployment** on a local network. No internet connection is required at runtime. A single Django process (daphne) serves both the web interface and the live-board WebSocket feed on port **2105**.

---

## Standalone Service Deployment

### Prerequisites

- Python 3.10+ installed
- SQLite3 available (usually pre-installed; must support WAL, 3.7.x+)
- Windows Server / Linux server environment

### Step 1: Prepare the Environment

```bash
# Create project directory
mkdir -p /opt/tabulation-app
cd /opt/tabulation-app

# Clone or copy project files
# (Copy all files from the development directory)
```

### Step 2: Set Up Python Environment

```bash
# Create virtual environment
python -m venv venv

# Activate
# Windows:
venv\Scripts\activate
# Linux/macOS:
source venv/bin/activate

# Install dependencies
pip install -r requirements.txt

# Run migrations
python manage.py migrate

# Collect static files (daphne serves them in production when DEBUG=0)
python manage.py collectstatic --noinput

# Create admin user
python manage.py createsuperuser
```

Alternatively, run `setup.sh` / `setup.bat`, which performs all of the above
idempotently (venv, dependencies, `.env` with a random secret key, migrations,
collectstatic, and an auto-created admin account).

### Step 3: Configure Services

#### systemd Service (Linux)

Create `/etc/systemd/system/tabulation-django.service`:

```ini
[Unit]
Description=Tabulation App (Django + daphne on port 2105)
After=network.target

[Service]
User=tabulation
WorkingDirectory=/opt/tabulation-app
Environment="PYTHONPATH=/opt/tabulation-app"
Environment="DJANGO_DEBUG=0"
ExecStart=/opt/tabulation-app/venv/bin/daphne -b 0.0.0.0 -p 2105 config.asgi:application
Restart=always

[Install]
WantedBy=multi-user.target
```

Enable and start the service:

```bash
sudo systemctl enable tabulation-django.service
sudo systemctl start tabulation-django.service
```

#### Windows Service

Use [NSSM](https://nssm.cc/) (or `launcher.py`, which handles install/update/serve
in one file) to run:

```
venv\Scripts\daphne.exe -b 0.0.0.0 -p 2105 config.asgi:application
```

### Step 4: Configure Firewall

Open **TCP 2105** (the single event port):

```bash
# Linux — preferred: the bundled helper scopes the rule to this machine's LAN subnet(s)
sudo bash scripts/setup-firewall-access.sh   # one-time sudoers setup
bash scripts/firewall.sh setup               # idempotent; also self-heals stale rules

# Windows — preferred: scripts/windows/firewall.ps1 (LocalSubnet-scoped),
# folded into TabulationApp.bat at every startup.
```

Manual equivalent if you prefer raw rules:

```bash
# Linux (ufw)
sudo ufw allow 2105/tcp

# Windows (PowerShell)
New-NetFirewallRule -DisplayName "Tabulation App" -Direction Inbound -LocalPort 2105 -Protocol TCP -Action Allow
```

### Step 5: Initial Configuration

1. Access the admin at `http://<server-ip>:2105/admin/` (or use the `/manage/` staff screens)
2. Create Brand configuration (pageant name, palette, logo) via Event Settings or Django admin
3. Add Rounds, Candidates, and Judges
4. Give judge devices the server address — they can open `http://<server-ip>:2105/connect/` to get the login URL

---

## Pre-Event Checklist (P0-3 LAN Integration Test)

Run these steps on the actual server **before** pageant day:

### 1. Provision the Server

```powershell
# Check Python version
python --version   # must be 3.10+

# Check SQLite version (must support WAL; 3.7.x+)
python -c "import sqlite3; print(sqlite3.sqlite_version)"
```

### 2. Network Configuration

- Assign a **static IP address** to the server
- Document the IP for all judge devices
- Test connectivity from each judge device:
  ```bash
  ping <server-ip>
  curl http://<server-ip>:2105/connect/
  ```

### 3. Load Test

- Simulate multiple judges submitting scores simultaneously
- Verify the live board updates in real-time
- Check for any latency or dropped connections

### 4. Backup Plan

- Database backup: `cp db.sqlite3 db.sqlite3.backup`
- Document emergency contact procedures

---

## Post-Event Procedures

### 1. Data Export

Use the built-in CSV export on the staff screens (`http://<server-ip>:2105/export/`) rather than hand-rolling a script.

### 2. Archive Event

Take the read-only snapshot (JSON + CSV, incl. final leaderboard):

```bash
python manage.py archive_event
```

Then keep a copy of the database: `cp db.sqlite3 tabulation_archive_$(date +%Y%m%d).sqlite3`

### 3. Clean Up

- Close the firewall to judges: `bash scripts/firewall.sh close` (Linux) or `TabulationApp.bat close` (Windows)
- Remove temporary files
- Stop services
- Secure the server
