# Tabulation App: Runbook

Operational procedures for running, maintaining, and recovering the pageant tabulation app.
Read this before any deployment or incident response.

**Server stack:** Django 5.1 + Channels served by **daphne** (ASGI, required for the live
WebSocket board). Static files via WhiteNoise; media served by an explicit URL route.
SQLite in WAL mode. Everything runs on port **2105** (the app's fixed event port; override with
`TABULATION_PORT` only if you must).

---

## Pre-Event Checklist (P0-3 LAN Integration Test)

Run these steps on the actual server **before** pageant day:

### 1. Provision the server

> **Shortcut:** `setup.bat` / `bash setup.sh` performs steps 1–3 idempotently on its own
> (venv + deps, `.env` with a random key, migrate, collectstatic, admin account). The manual
> steps below remain the reference/fallback.

```powershell
# Check Python version
python --version   # must be 3.10+

# Check SQLite version (must support WAL; 3.7.x+)
python -c "import sqlite3; print(sqlite3.sqlite_version)"

# Create and activate venv, install deps
python -m venv .venv
.venv\Scripts\activate.ps1
pip install -r requirements.txt   # includes daphne + whitenoise
```

### 2. Production secrets (`.env`)

Create `.env` next to `manage.py` (template: `.env.example`, never commit the real file):

```
DJANGO_SECRET_KEY=<generate: python -c "import secrets; print(secrets.token_urlsafe(48))">
DJANGO_DEBUG=0
DJANGO_ALLOWED_HOSTS=*          # or pin: <SERVER-LAN-IP>,127.0.0.1
```

### 3. Initialize the database

```powershell
python manage.py migrate
python manage.py collectstatic --noinput   # WhiteNoise needs this once (and after any static change)
python manage.py createsuperuser           # admin account
```

### 4. Configure the pageant: one command does most of it

`seed_event` creates the five Excel rounds, all candidates, and judge accounts in one shot:

```powershell
# Roster file (one "NUMBER,Name" per line; # comments allowed):
python manage.py seed_event --file roster.txt --pageant "Miss Totolan 2026" `
    --judges "Juan Dela Cruz;Ana Reyes"

# Or inline:
python manage.py seed_event --candidates "1=Alice Santos;2=Bea Cruz" --judges "Juan Dela Cruz"
```

- Default rounds (from the August 2026 workbook): Production Number (10), Talent (10),
  Interview (30), Swimsuit (25), Evening Gown (25). Override with `--rounds-file` if needed.
- Each judge gets a linked login: username = derived email (`first.last@event.local`) and an
  initial password — the seeder's default, or `--judge-password <pw>`; the command prints every
  judge's password in its output. Tell judges their logins.
- The command refuses to run if scores already exist; safe against accidents.

> **Rotate initial passwords before event night.** Every account still using an initial password
> (the admin one from setup, seeded judges, …) should be changed. Admins rotate their own: log in →
> **My Settings** → Password card (or Django admin → Users). Judges have no self-service card —
> an admin resets them from **Judges** → Reset (blank field auto-generates a readable password,
> shown once), so hand the judge their new login during setup.

Then finish branding in the browser:

1. Log in as admin → `/manage/settings/` → pageant name, slogan, palette, logo, board background.
2. Review rounds/candidates/judges at `/manage/rounds/`, `/manage/candidates/`, `/manage/judges/`.
3. Optionally restrict which judges score which round (Rounds UI → judge assignment).
   **Empty assignment = every judge may score that round** (the safe default).

### 5. LAN connectivity test

From a tablet/phone on the same WiFi:

1. Open `http://<SERVER-LAN-IP>:2105/login/` and log in as a judge → `/score/home/` renders.
2. Submit scores for one round → success message; resubmitting the same round updates, no duplicates.
3. Open `http://<SERVER-LAN-IP>:2105/board/` from a second device → leaderboard appears and
   updates live (WebSocket; auto-falls back to 2.5 s polling if WS is blocked).
4. Lock a round (admin dashboard) → judge gets "round is locked" on submit; unlock → scoring resumes.
5. Test on **both** Chrome/Edge (Windows tablet) and Safari/Chrome (iPad).

6. Hand judges the connection page: open `http://<SERVER-LAN-IP>:2105/connect/` once on your own
   phone; it shows the login URL big, a copy button, and 3 plain-language steps. Everyone else
   can type that address themselves; the page works from any device even when the public board is off.

If devices can't connect at all, check the firewall first; see **Firewall: LAN Access** below:
Linux `scripts/firewall.sh status` explains what's wrong (one command fixes stale rules); Windows
`TabulationApp.bat status` prints OPEN/CLOSED for :2105 (the launcher itself opens the port at
startup, raising one UAC prompt when the rule is missing).

### 6. Known failure modes to watch for

| Symptom | Cause | Fix |
|---------|-------|-----|
| Phone/tablet can't reach the app at all | ufw allows :2105 only from a *different* subnet (e.g. rule says `192.168.0.0/24`, server is on `192.168.1.x`) or no rule at all | `sudo bash scripts/firewall.sh setup`: detects stale rules, replaces them with a subnet-scoped covering one; see **Firewall: LAN Access** below |
| WebSocket fails to connect | Firewall blocking ws:// | Board auto-falls back to HTTP polling; still works, slightly delayed |
| "database is locked" errors | SQLite WAL not enabled or old sqlite3 version | Verify `sqlite_version >= 3.7`; check settings `init_command` |
| Static files missing (CSS/JS unstyled) | `collectstatic` not run after a code change | `python manage.py collectstatic --noinput`, restart server |
| Judge gets **403** on submit | Round has judge assignments and this judge isn't one of them | Add the judge to that round in `/manage/rounds/`, or clear assignments (= all judges) |
| Board shows nothing / "waiting" | No scores yet, or `board_public` off + viewer not logged in | Public board: enable Brand → board_public. Private board: viewers must log in |
| Scores not appearing on board | Round is finalized (locked) | Unlock the round in the admin dashboard |

---

## Firewall: LAN Access (one-time setup, per server OS)

Judges' phones/tablets must reach the server on **:2105** (the app's fixed event port). With an
active firewall (**ufw** on Arch/CachyOS, Debian/Ubuntu) inbound :2105 can be silently dropped,
including when a rule for 2105 *exists* but only covers a **different subnet** than the server's
current one (classic after moving networks: allowed from `192.168.0.0/24`, server now on
`192.168.1.x`).

**One-time setup (per server):**

```bash
sudo bash scripts/setup-firewall-access.sh
```

Installs `/usr/local/bin/tabulation-firewall` + a scoped sudoers entry granting your user
passwordless access to exactly `setup | close | status`. From then on, `./TabulationApp.sh`
opens :2105 automatically at every startup (and prints a hint if it can't).

**Commands** (`scripts/firewall.sh`; all but `check` need root):

| Command | Effect |
|---------|--------|
| `sudo bash scripts/firewall.sh setup` | Idempotently allow inbound TCP 2105 **from this machine's LAN subnet(s) only** (prefix length read from the live interfaces). Existing rules for the port that don't cover this machine are treated as stale and replaced. No-op when ufw is absent/inactive or a covering rule already exists. `--dry-run` supported. |
| `sudo bash scripts/firewall.sh close` | **Post-event lockdown**: deletes every allow rule for 2105. Reopen with `setup` (or just re-run the launcher). |
| `sudo bash scripts/firewall.sh status` | Listener state + all :2105 rules + whether they actually cover this machine. |
| `bash scripts/firewall.sh check` | Unprivileged probe used by the launcher (`nofirewall` / `inactive` / `needs-root`). |

Security notes:

- `setup` scopes the allow rule to the server's own subnet(s) (e.g. `192.168.1.0/24`), tighter
  than any-source, and it **self-heals**: because the launcher re-runs `setup` at every boot, a
  network change (new DHCP subnet) is fixed automatically instead of leaving a stale rule behind.
- Multi-subnet venues or Tailscale/VPN clients (`100.64.0.0/10`): widen deliberately with
  `TABULATION_FIREWALL_CIDR=<net/bits>, e.g.
  `sudo TABULATION_FIREWALL_CIDR=10.0.0.0/8 bash scripts/firewall.sh setup`. The override is
  sticky: re-running plain `setup` afterwards keeps whatever rule already covers the host, so
  remove it first (`close`, then re-setup with the override) to change scope.
- Logic is covered by a stubbed test harness, no root needed: `bash scripts/tests/firewall_test.sh`.

### Windows servers

`TabulationApp.bat` is all-in-one: at every startup it checks the firewall and, when TCP 2105 is
closed, raises a single UAC prompt to open it. The engine lives in `scripts\windows\firewall.ps1`:

| Action | How |
|--------|-----|
| Open :2105 to the LAN | Just run `TabulationApp.bat` and approve the UAC prompt. Or, from an elevated PowerShell: `powershell -NoProfile -ExecutionPolicy Bypass -File scripts\windows\firewall.ps1 setup` |
| Check what's open | `TabulationApp.bat status`: prints OPEN/CLOSED for :2105; works without elevation |
| Post-event lockdown | `TabulationApp.bat close` (self-elevates): removes **every** inbound allow rule for the port |

Semantics mirror `firewall.sh`: rules are scoped to Windows' built-in `LocalSubnet` keyword, so
they follow DHCP changes automatically (no stale-subnet trap); `setup` is idempotent and rebuilds
a rule that drifted; `close` is the post-event lockdown. `TABULATION_PORT` overrides the port in
both scripts if you ever move off 2105.

**If the helper scripts themselves misbehave** (they ship untested on real hardware; dry-run them
before event day), use plain `netsh` from an **elevated Command Prompt** as the fallback:

```bat
:: open :2105 to the local subnet
netsh advfirewall firewall add rule name="Tabulation App (TCP 2105)" dir=in action=allow protocol=TCP localport=2105 remoteip=localsubnet
:: remove it again (post-event lockdown)
netsh advfirewall firewall delete rule name="Tabulation App (TCP 2105)"
```

**Migrating an install from the old port 8080** (rules added while debugging): remove the legacy
allows once, then let the new setup take over:

```bash
TABULATION_PORT=8080 sudo bash scripts/firewall.sh close   # deletes every :8080 allow rule
sudo bash scripts/firewall.sh setup                        # opens :2105, subnet-scoped
```

---

## Setup & Updates

**First-time install (one command).** On a fresh clone, run the installer; it creates the venv,
installs dependencies, generates `.env` (random secret key, `DEBUG=0`), applies migrations,
collects static files, and creates an `admin` account if none exists (password shown once and
saved in the gitignored `.env` as `ADMIN_INITIAL_PASSWORD`; change it at `/admin/`).

* Windows: double-click `setup.bat`
* Linux / macOS: `bash setup.sh`

Both are **idempotent**: re-run any time to repair a missing piece; nothing already set up is
touched. Afterwards start the server as usual (`TabulationApp.bat` / `TabulationApp.sh`, or a
service install below). A fresh install has no event data yet; seed rounds/candidates/judges
with `seed_event` (step 4 of the checklist) or add them in the admin UI.

**Updating an existing install:**

* Windows: `update.bat`
* Linux / macOS: `bash update.sh`

Both do `git pull --ff-only` → re-run setup (new deps, migrations, static files) → restart the
installed service (`TabulationApp` via NSSM, `tabulation-app` via systemd), or tell you to
restart the launcher window. They refuse to clobber local edits; commit or stash first.

Notes:

- `.env`, `db.sqlite3` and `media/` are gitignored and never touched by updates.
- Dependency installs are skipped while `requirements.txt` is unchanged (`.venv/.deps-stamp`),
  so re-runs are fast and work offline.
- Windows batch files carry CRLF endings via `.gitattributes`; don't "fix" them to LF.

**Offline install bundle (no internet on the venue machine):**

```bash
bash scripts/make-bundle.sh            # Linux bundle -> dist/TabulationApp-<VERSION>-linux.zip
bash scripts/make-bundle.sh win64      # Windows x64 bundle (Python 3.12 wheels by default)
bash scripts/make-bundle.sh win64 3.11 # ...targeting a different Python minor version
```

The zip contains the committed code plus pre-downloaded wheels in `vendor/`. Unzip on the target
machine and run `setup.bat` / `setup.sh`; they detect `vendor/` and install with `--no-index`,
zero network calls. The bundle snapshots **git HEAD**, so commit (or tag) before bundling a
release. On Windows, the target machine's Python minor version must match the bundle's.

**Windows binary (appliance build, no Python on the venue machine):**

```bash
bash scripts/build-windows-binary.sh   # local smoke build; real releases build in CI
```

Every release also builds `TabulationApp-<VERSION>-windows-x64.zip` on a windows-latest runner
(PyInstaller one-dir: `TabulationApp.exe` + `_internal/`), **smoke-runs the exe there** (first-run
bootstrap + HTTP check) and attaches it to the GitHub Release. A Windows exe cannot be cross-built
from Linux, so CI is the only place the real artifact is produced; the local build validates the
same spec/entry script on Linux first. Double-clicking the exe mirrors `setup.sh`: `.env` with a
random key, migrations, collectstatic, `admin` account with a random password printed to the
console (also in `.env` as `ADMIN_INITIAL_PASSWORD`). Data lives next to the exe (or
`%LOCALAPPDATA%\TabulationApp` if that's read-only). See README.md → "Windows binary".

**All-in-one launcher (`launcher.py`): one file replaces setup/update/launch/firewall:**

Pure stdlib, cross-platform. One command does everything the batch/shell scripts did:

```
python3 launcher.py                 # (= launch:) install -> firewall -> serve daphne
python3 launcher.py install         # idempotent install only
python3 launcher.py update          # git pull --ff-only -> install -> restart service
python3 launcher.py serve           # port guard + banner + daphne
python3 launcher.py status          # listener + firewall picture for the port
python3 launcher.py close           # post-event lockdown (remove every allow rule)
python3 launcher.py firewall <setup|close|status|check> [--dry-run]
python3 launcher.py setup-firewall-access   # one-time (Linux, sudo): passwordless root helper
```

It is compiled to a Windows exe with the same PyInstaller flow:

```bash
bash scripts/build-windows-binary.sh launcher   # -> dist/TabulationLauncher[-VERSION-tag].zip
```

The Release workflow builds **and smoke-runs both exes** on windows-latest (`TabulationApp.exe`
from `entry.py`, `TabulationLauncher.exe` from `launcher.py`) and attaches both zips. Frozen-mode
contract is identical to the app binary: user data (`.env`, `db.sqlite3`, `staticfiles/`, `media/`)
lives next to the exe; code/templates/static come from the bundle (`TABULATION_BUNDLE_DIR`).

**WinBoat / real-Windows verification checklist** (the local Linux smoke build cannot catch
Windows-only breakage; run this in WinBoat or on a Windows box before an event):

1. Unzip `TabulationLauncher-<VERSION>-windows-x64.zip` anywhere writable; double-click
   `TabulationLauncher.exe`. Expect: `Generating .env`, migrations, collectstatic, a printed
   random `admin` password, then the banner and `Listening on TCP address 0.0.0.0:2105`.
2. Open `http://127.0.0.1:2105/login/` in the VM's browser; log in as `admin`.
3. Firewall: a second device on the same LAN (or the WinBoat host via port-forward) hits
   `http://<vm-ip>:2105/connect/`. If judges can't reach it, run from an elevated prompt:
   `TabulationLauncher.exe firewall setup`, then re-check with `... firewall status`.
4. Re-run the exe (idempotency): it must skip bootstrap and just serve; no duplicate admin,
   `.env` untouched.
5. Post-event lockdown: `TabulationLauncher.exe close` (one UAC prompt) removes all :2105 allows;
   `status` then shows the port closed.
6. Also verify from a **source checkout** inside WinBoat: `python launcher.py install` then
   `python launcher.py serve`: the venv path must work identically.

**Cutting a release:** bump `VERSION`, commit, `git tag vX.Y.Z && git push && git push --tags`.
The Release workflow re-runs the test suite, builds + smoke-runs the Windows binary, verifies the
tag matches `VERSION`, and publishes a GitHub Release: source zipball attached automatically (the
install path for machines without git) plus the Windows binary zip. The version is shown in the
admin dashboard footer.

---

## Startup Procedure

**Quick start (one-shot launcher):** for interactive use just run the bundled script; it runs
the idempotent setup (venv, deps, `.env`, migrations, static files, admin account) via
`setup.bat`/`setup.sh`, then starts daphne on 2105:

* Windows: double-click `TabulationApp.bat`
* Linux / macOS: `./TabulationApp.sh`

Both refuse to start if port 2105 is already taken. Use the manual procedure below (or NSSM/systemd)
when you need a service that survives reboots or runs unattended.

**Always start with daphne, not `runserver`**: `runserver` cannot serve WebSockets reliably
under Channels 4.

```powershell
# On the server:
cd "C:\Path\To\Tabulation App"
.venv\Scripts\activate.ps1
python -m daphne -b 0.0.0.0 -p 2105 config.asgi:application
```

### Windows service (NSSM), for unattended boot

```powershell
nssm install TabulationApp "C:\Path\To\.venv\Scripts\python.exe" "-m daphne -b 0.0.0.0 -p 2105 config.asgi:application"
nssm start TabulationApp
```

Set NSSM's *Working directory* to the app folder so `.env` and `db.sqlite3` resolve.

### Linux (systemd), fallback

```ini
# /etc/systemd/system/tabulation-app.service
[Unit]
Description=Tabulation App
After=network.target

[Service]
WorkingDirectory=/path/to/Tabulation App
ExecStart=/path/to/Tabulation\ App/.venv/bin/python -m daphne -b 0.0.0.0 -p 2105 config.asgi:application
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

## Event Night: Getting Every Device On The LAN

The single most common event-night failure is devices that simply can't reach the server.
Work through this in order when a phone/tablet/laptop won't connect:

1. **Same network?** The device must be on the *same WiFi/LAN* as the server machine; guest
   networks, mobile data and phone hotspots are all different networks. On venue routers,
   "AP/client isolation" silently blocks device-to-device traffic; ask the venue to disable it
   (or use a dedicated travel router for the scoring LAN).
2. **Server firewall open?** Linux: `bash scripts/firewall.sh status`. Windows:
   `TabulationApp.bat status` prints OPEN/CLOSED for :2105 (re-running the launcher opens the
   port; `TabulationApp.bat close` is the post-event lockdown).
3. **Right address, right scheme?** `http://<server-ip>:2105/...`: plain `http`, never `https`.
   The server's LAN IP can change between DHCP leases; re-check it on the server machine
   (`ip addr` / `ipconfig`) or just open `/connect/` from a device that *can* reach it; the page
   always shows the address as this request arrived.
4. **Hand out `/connect/`.** Open it once on your own phone and let judges copy/type the URL;
   no QR needed, works on any browser, and never exposes standings data.
5. **Two-phone sanity check** (do this before doors open): one phone loads `/login/`, the other
   loads `/board/` (with `board_public` on). If both work, the LAN is good.

Sticky-IP tip: if the venue router supports it, reserve a fixed DHCP lease for the server's MAC,
then the address you printed never changes mid-event.

---

## Key URLs

| Page | URL | Who |
|------|-----|-----|
| **Device connection help** | `/connect/` | anyone: login URL + copy button + steps; safe to share, exposes no data |
| Login | `/login/` | judges + staff |
| Score entry (judge home) | `/score/home/` | judges |
| Live board | `/board/` | anyone if `board_public`, else staff/judges |
| Admin dashboard | `/manage/dashboard/` | admin (round lock/unlock, stats, reset) |
| Judges / Rounds / Candidates / Settings | `/manage/judges/` etc. | admin |
| CSV export | `/export/` | admin: one row per score entry |
| Reset all scores | `/reset/scores/` (POST) or admin dashboard | admin |
| Django admin | `/admin/` | superuser (Users live at `/admin/tabapp/user/`) |

---

## Judge Accounts: Password Rules

Django's standard validators apply to every account created through the app:

- At least **6 characters**
- Not entirely numeric
- Not a commonly-used password

The seeder's initial password satisfies all three, so seeded accounts work out of the box. For
event day this is a LAN-only appliance; changing passwords is optional but recommended. To reset a
forgotten password: on `/manage/judges/`, click **Reset** next to the judge — leave the field blank
to auto-generate a readable password and hand it over from the one-time success message (the old
password stops working immediately; judges have no self-service rotation, so run the reset again
if they need a different password later). Django admin → Users → *Change password* still works as
an alternative for staff accounts.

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

Note: if the server runs with WAL enabled you may see `db.sqlite3-wal` / `db.sqlite3-shm`;
copy all three together (or checkpoint first: `sqlite3 db.sqlite3 "PRAGMA wal_checkpoint(TRUNCATE);"`)
to get a consistent single-file backup.

### Post-event archive (permanent record)

After an event is finished, snapshot it to plain files that survive the database:

```powershell
python manage.py archive_event --label "SUMMER-2026"
```

Writes `archives/event_<timestamp>_<label>.json` (brand, roster, rounds, judges, every score
with audit timestamps, and the final leaderboard as computed by the live engine) plus a flat
`scores_<timestamp>_<label>.csv` for spreadsheets. The command is read-only; it never touches
the database. Pair with `reset_scores --yes` when starting a fresh event on the same server.

---

## Data Export (CSV): implemented

1. Log in as admin.
2. Navigate to `/export/`.
3. Download CSV with columns: Candidate, Number, Round, Judge, Score, Created, Edited;
   one row per score entry (so you can audit individual judge inputs, not just averages).
4. The grand total and rankings live on the board; recompute from this CSV if needed.

---

## Incident Response

### Scores are wrong / need to be cleared mid-event

Two equivalent options, both destructive; confirm before using:

- **Admin dashboard** (`/manage/dashboard/`) → "Reset all scores" button.
- **Headless:** `python manage.py reset_scores --yes`

Candidates, rounds, and judge accounts are kept; only Score rows are deleted.

### Server crashes / database corrupts

1. Stop the server.
2. Restore from backup: `copy db.sqlite3.bak.* db.sqlite3`
3. Restart the server (daphne).
4. If no backup exists, contact the developer; SQLite recovery tools may help.

### A judge can't log in

1. Check Django admin → Users (`/admin/tabapp/user/`) → user is active, role = `judge`.
2. Check `/manage/judges/` → a Judge record exists with an email matching the login username.
3. Forgot password: **Reset** on `/manage/judges/` (auto-generates one and shows it once — see
   *Judge Accounts* above). The old password cannot be revealed; Django stores it hashed.
4. Username is the derived email (`first.last@event.local`); list all users with:
   `python manage.py shell -c "from tabapp.models import User; [print(u.username, u.role) for u in User.objects.all()]"`

### Live board not updating

1. Check the connection indicator on the board page. WebSocket is primary; the client
   auto-falls back to HTTP polling (`/board/data/`) after a 3 s timeout, so scores still
   appear even when WS is blocked; just up to ~2.5 s stale.
2. If nothing updates at all: check daphne is running and no firewall blocks port 2105.
3. Board snapshot is sent on connect, so a freshly-opened board always shows current state.

### Brand changes not reflecting

1. CSS variables are live; no restart needed after saving in `/manage/settings/`.
2. If the palette isn't updating: hard refresh (Ctrl+Shift+R).
3. If the logo/background isn't showing: check `media/` contains the file and the server was
   restarted after adding new static assets (`collectstatic --noinput`).

---

## Maintenance Tasks

| Task | Frequency | Command |
|------|-----------|---------|
| Backup db.sqlite3 | Before & after every event | `copy db.sqlite3 db.sqlite3.bak.*.sqlite3` |
| Check SQLite version | Once per server setup | `python -c "import sqlite3; print(sqlite3.sqlite_version)"` |
| Review score audit trail | After every event | `/export/` → inspect Created/Edited columns |
| Clear old sessions (if needed) | Monthly | `python manage.py clearsessions` |

---

## Rollback Procedure

If a code change breaks the app:

1. Stop the server.
2. Restore from git: `git checkout <previous-commit> -- .`
3. Restore database from backup if migrations were run.
4. Re-run `collectstatic --noinput`, then restart daphne.

---

## Contact / Support

- Codebase review and bug history: `CODEBASE_REVIEW.md`
- Architecture decisions: `.scratch/tabulation-app/map.md` and `issues/`
- Feature specs: `MISSING_FEATURES.md`
- Design spec: `DESIGN_SPEC.md`