# Tabulation App: Setup Instructions

> For deployment on an event server, `RUNBOOK.md` is the authoritative guide.
> This document covers local development setup.

## Prerequisites

### System Requirements
- **Python:** 3.10 or higher
- **SQLite:** 3.7.x or higher (with WAL support)

### Operating Systems
- Windows (primary target)
- macOS
- Linux

---

## Quick Start (Local Development)

The easiest path is the one-shot launcher — it performs every step below
idempotently (venv, dependencies, `.env`, migrations, collectstatic, admin
account) and starts daphne on port **2105**:

```bash
./TabulationApp.sh        # Linux/macOS
TabulationApp.bat         # Windows
```

For a manual setup, follow the steps below.

### 1. Clone and Navigate

```bash
cd "/mnt/WorkDisk/1Projects/Tabulation App"
```

### 2. Set Up Python Virtual Environment

```bash
# Create virtual environment
python -m venv .venv

# Activate virtual environment
# Windows:
.venv\Scripts\activate
# macOS/Linux:
source .venv/bin/activate

# Install dependencies
pip install -r requirements.txt
```

### 3. Set Up Django Database

```bash
# Run migrations
python manage.py migrate

# Create superuser (admin)
python manage.py createsuperuser
# Follow prompts to set username, email, password
```

### 4. Initialize Brand Configuration

```bash
# Use Django shell or admin interface to create Brand record
python manage.py shell
```

```python
from tabapp.models import Brand
Brand.objects.create(
    pageant_name="Miss Totolan 2026",
    palette={
        "primary": "#1f6feb",
        "accent": "#f97316",
        "bg": "#0b1020",
        "surface": "#141b2e",
        "text": "#e6edf7"
    }
)
```

### 5. Add Rounds, Candidates, and Judges

Via Django admin (`http://localhost:2105/admin/`) or shell:

```python
# Create rounds
from tabapp.models import Round
Round.objects.bulk_create([
    Round(name="Talent", max_score=10, order=1),
    Round(name="Interview", max_score=30, order=2),
    Round(name="Swimsuit", max_score=25, order=3),
    Round(name="Gown", max_score=25, order=4),
    Round(name="Production", max_score=10, order=5),
])

# Create candidates
from tabapp.models import Candidate
Candidate.objects.bulk_create([
    Candidate(number=1, name="Candidate One"),
    Candidate(number=2, name="Candidate Two"),
    # ... add more
])

# Create judges
from tabapp.models import Judge
Judge.objects.bulk_create([
    Judge(name="Judge One", email="judge1@example.com"),
    Judge(name="Judge Two", email="judge2@example.com"),
    # ... add more
])
```

### 6. Start the Server

```bash
# Development (Django runserver):
python manage.py runserver 0.0.0.0:2105

# Production-equivalent (daphne, serves HTTP + WebSocket):
daphne -b 0.0.0.0 -p 2105 config.asgi:application
```

---

## Project Structure

```
Tabulation App/
├── config/                  # Django project settings
│   ├── settings.py          # All settings; read before editing
│   ├── asgi.py              # ASGI entry: HTTP + WebSocket
│   └── urls.py              # Root URLs
├── tabapp/                  # Django application
│   ├── models.py            # Data models
│   ├── views.py             # HTTP views
│   ├── services.py          # Scoring engine (compute_leaderboard)
│   ├── consumers.py         # WebSocket consumers
│   ├── urls.py              # URL routing
│   ├── templates/           # HTML templates
│   ├── static/              # Self-contained CSS + JS + fonts (no CDNs)
│   └── migrations/          # Django migrations
├── launcher.py              # All-in-one entry: install/update/serve/status/close
├── setup.sh / setup.bat     # One-shot idempotent installer
├── TabulationApp.sh / .bat  # One-shot launchers (setup → daphne on 2105)
├── requirements.txt         # Python dependencies
├── manage.py                # Django management script
└── README.md                # Project readme
```

---

## Configuration

### Environment Variables

Generated into `.env` by `setup.sh`/`setup.bat` (never committed):

| Variable             | Default    | Description                                  |
|----------------------|------------|----------------------------------------------|
| `DJANGO_SECRET_KEY`  | random     | Django secret key (32-char, auto-generated)    |
| `DJANGO_DEBUG`       | `1`        # Debug mode; set `0` in production   |
| `DJANGO_ALLOWED_HOSTS` | localhost | Comma-separated hosts (LAN IP + 127.0.0.1)    |
| `TABULATION_PORT`    | `2105`     # Event port override; keep at 2105   |

### Django Settings

Key settings in `config/settings.py`:
- `DEBUG` from `DJANGO_DEBUG` (development only)
- `ALLOWED_HOSTS` from `DJANGO_ALLOWED_HOSTS`
- SQLite in WAL mode with `busy_timeout=5000` for concurrency safety

---

## Testing

```bash
# Run the Django test suite
python manage.py test tabapp
```
