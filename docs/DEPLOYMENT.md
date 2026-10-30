# Tabulation App — Deployment Guide

## Deployment Overview

The Tabulation App is designed for **LAN-based deployment** on a local network. No internet connection is required at runtime. The app can be deployed as:

1. **Standalone Django + Rust services** (web-based access)
2. **Tauri desktop application** (packaged desktop app)

---

## Option 1: Standalone Service Deployment

### Prerequisites

- Python 3.10+ installed
- Rust 1.70+ installed (for backend)
- SQLite3 available (usually pre-installed)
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

# Create admin user
python manage.py createsuperuser
```

### Step 3: Set Up Rust Backend

```bash
cd tabulation_rust

# Build release binary
cargo build --release

# The binary will be at:
# target/release/tabulation_rust (Linux/macOS)
# target/release/tabulation_rust.exe (Windows)
```

### Step 4: Configure Services

#### systemd Service (Linux)

Create `/etc/systemd/system/tabulation-django.service`:

```ini
[Unit]
Description=Tabulation App Django Backend
After=network.target

[Service]
User=tabulation
WorkingDirectory=/opt/tabulation-app
Environment="PYTHONPATH=/opt/tabulation-app"
ExecStart=/opt/tabulation-app/venv/bin/python manage.py runserver 0.0.0.0:8000
Restart=always

[Install]
WantedBy=multi-user.target
```

Create `/etc/systemd/system/tabulation-rust.service`:

```ini
[Unit]
Description=Tabulation App Rust Backend
After=network.target

[Service]
User=tabulation
WorkingDirectory=/opt/tabulation-app/tabulation_rust
Environment="DATABASE_URL=sqlite:/opt/tabulation-app/tabulation_rust/tabulation.db"
ExecStart=/opt/tabulation-app/tabulation_rust/target/release/tabulation_rust
Restart=always

[Install]
WantedBy=multi-user.target
```

Enable and start services:

```bash
sudo systemctl enable tabulation-django.service
sudo systemctl enable tabulation-rust.service
sudo systemctl start tabulation-django.service
sudo systemctl start tabulation-rust.service
```

#### Windows Service

Use [NSSM](https://nssm.cc/) or Windows Service Manager to run:

- Django: `python manage.py runserver 0.0.0.0:8000`
- Rust: `tabulation_rust.exe`

### Step 5: Configure Firewall

Open ports:
- **8000** — Django web interface
- **2260** — Rust authentication API

```bash
# Linux (ufw)
sudo ufw allow 8000/tcp
sudo ufw allow 2260/tcp

# Windows (PowerShell)
New-NetFirewallRule -DisplayName "Tabulation Django" -Direction Inbound -LocalPort 8000 -Protocol TCP -Action Allow
New-NetFirewallRule -DisplayName "Tabulation Rust" -Direction Inbound -LocalPort 2260 -Protocol TCP -Action Allow
```

### Step 6: Initial Configuration

1. Access the Django admin at `http://<server-ip>:8000/admin/`
2. Create Brand configuration (pageant name, palette, logo)
3. Add Rounds, Candidates, and Judges
4. Distribute the server IP to all judge devices on the LAN

---

## Option 2: Tauri Desktop Application Deployment

### Prerequisites

- Rust 1.70+
- Node.js (for Tauri build tools)
- Platform-specific build tools:
  - Windows: Visual Studio Build Tools
  - macOS: Xcode
  - Linux: libwebkit2gtk-4.0-dev, libayatana-appindicator3-dev

### Step 1: Install Tauri CLI

```bash
cargo install tauri-cli
```

### Step 2: Build the Application

```bash
cd src-tauri

# Development mode
tauri dev

# Production build
tauri build
```

### Step 3: Distribution

The built application will be in `src-tauri/target/release/`:

- **Windows:** `.msi` or `.exe` installer
- **macOS:** `.dmg` or `.app`
- **Linux:** `.deb` or AppImage

### Step 4: Deployment Package

Create a deployment package containing:

1. Tauri desktop application
2. Rust backend binary (if not bundled)
3. Configuration files
4. Setup instructions

---

## Pre-Event Checklist (P0-3 LAN Integration Test)

Run these steps on the actual server **before** pageant day:

### 1. Provision the Server

```powershell
# Check Python version
python --version   # must be 3.10+

# Check SQLite version (must support WAL — 3.7.x+)
python -c "import sqlite3; print(sqlite3.sqlite_version)"

# Check Rust binary
./tabulation_rust/target/release/tabulation_rust --help
```

### 2. Network Configuration

- Assign a **static IP address** to the server
- Document the IP for all judge devices
- Test connectivity from each judge device:
  ```bash
  ping <server-ip>
  curl http://<server-ip>:8000
  curl http://<server-ip>:2260/health
  ```

### 3. Load Test

- Simulate multiple judges submitting scores simultaneously
- Verify the live board updates in real-time
- Check for any latency or dropped connections

### 4. Backup Plan

- Database backup: `cp db.sqlite3 db.sqlite3.backup`
- Rust binary backup: `cp tabulation_rust/target/release/tabulation_rust tabulation_rust.backup`
- Document emergency contact procedures

---

## Post-Event Procedures

### 1. Data Export

```bash
# Export scores to CSV for reporting
python manage.py shell
```

```python
from tabapp.models import Score, Candidate, Round
import csv

with open('scores_export.csv', 'w', newline='') as f:
    writer = csv.writer(f)
    writer.writerow(['Candidate', 'Round', 'Judge', 'Score'])
    for score in Score.objects.all():
        writer.writerow([
            score.candidate.name,
            score.round_field.name,
            score.judge.name,
            score.value
        ])
```

### 2. Archive Database

```bash
cp db.sqlite3 tabulation_archive_$(date +%Y%m%d).sqlite3
```

### 3. Clean Up

- Remove temporary files
- Stop services
- Secure the server
