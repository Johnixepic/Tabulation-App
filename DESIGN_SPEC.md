# Tabulation App: Design Spec & Bug Register

## Status: Core stack verified end-to-end (2026-09-02)

All nine e2e checks pass: scoring, leaderboard computation, board rendering,
lock/unlock guards, access control, brand JSON, idempotency, prefilled scores,
module imports. The app is ready for deployment on the Windows server; only
integration testing with real judges and a live LAN remains before pageant day.

---

## Architecture (locked)

- **Framework**: Django 5.1 + Channels (InMemoryChannelLayer)
- **DB**: SQLite with WAL + busy_timeout=5000 (must live on server local disk, never NFS/SMB)
- **Server OS**: Windows primary; systemd auto-start also supported (Linux/Arch fallback)
- **Port**: 2026
- **Deployment**: `python manage.py runserver 0.0.0.0:2026` + NSSM (Windows service) or systemd
- **NO Docker** (user-decided; reconsider only if Python can't be installed on server)
- **Auth**: hybrid; admin (staff, full control) plus judge (guest, per-judge login account)
- **Scoring model**: round avg = mean of valid judge inputs; grand total = sum of five round averages; rank descending with deterministic tie-break by candidate number
- **Locking**: admin lock/unlock per round; locked rounds block judge scoring (both UI redirect and API 400)
- **Edit audit**: score modifications logged via `edited_at`/`edited_by` on Score
- **Theming**: CSS variables from Brand.palette; live-recolors all screens; logo optional
- **MCP server** (`mcp_server/`): separate lightweight process exposing branding tools to AI agents (requires `fastmcp` package)

---

## Bugs found & fixed (this session)

| # | File | Issue | Fix |
|---|------|-------|-----|
| 1 | `tabapp/models.py` | `ROLE_JUDGE` undefined → NameError at import | Renamed to `ROLEJudge` |
| 2 | `tabapp/services.py` | `Decimal(0) += float(avg)` TypeError crash | Changed accumulator to `0.0`; use `float(avg)` |
| 3 | `tabapp/models.py` | `default_palette(self)` called without `self` → TypeError | Added `@staticmethod` |
| 4 | `tabapp/views.py` | Missing `round_scores` view → AttributeError on URL match | Added `round_scores()` with round-finalized guard |
| 5 | `tabapp/views.py` | Template names had `"tabapp/"` prefix but templates live in `tabapp/templates/` | Stripped prefix from all 4 render/template_name refs |
| 6 | `config/settings.py` | Plural `init_commands` in DB OPTIONS not recognized by Django → sqlite3.connect TypeError | Changed to singular `init_command` semicolon string |
| 7 | `config/settings.py` | No `TEMPLATES` setting → admin.E403 + all render() fail | Added TEMPLATES with DIRS=`tabapp/templates/`, APP_DIRS=True, request/auth/messages processors |
| 8 | `tabapp/views.py` | `redirect("tabapp:score_home")` but URL name is `score-home` → NoReverseMatch | Fixed both redirect calls to use hyphen |
| 9 | `tabapp/views.py` | `score_submit` accepted scores for locked rounds (API bypass) | Added `if rnd.finalized: return 400` guard |
|10 | `tabapp/templates/score_round.html` | `{{ values.c.pk }}` literal lookup never prefills per-candidate values | Added `get_value` filter in `tabapp_tags.py`; template now uses `{{ values|get_value:c.pk }}` + `{% load tabapp_tags %}` |
|11 | `tabapp/templatetags/tabapp_tags.py` | `safejson` used `json.dumps` without `import json` → NameError at render time | Added `import json` |

---

## Known gaps / TODO (non-blocking)

- `round_active()` in `services.py` is defined but never called: dead code, cosmetic only
- No Django test suite exists yet (recommend adding before pageant day)
- MCP server requires `fastmcp` package; must be installed on Windows server separately
- Score range validation is present but no input sanitization beyond decimal parse
- No rate limiting or brute-force protection on login (acceptable for staff-only LAN)

---

## How to run

```bash
cd "/mnt/WorkDisk/Programmers Guild/Tabulation App"
.venv/bin/python manage.py migrate   # one-time
.venv/bin/python manage.py runserver 0.0.0.0:2026
```

Windows auto-start:
```
nssm install tabulation-app "C:\Path\To\python.exe" "-m django runserver 0.0.0.0:2026"
nssm start tabulation-app
```

Linux auto-start (systemd):
```ini
# /etc/systemd/system/tabulation-app.service
[Service]
WorkingDirectory=/path/to/project
ExecStart=/path/to/.venv/bin/python manage.py runserver 0.0.0.0:2026
```

---

## Git status (local-only, no remote)

- Commits: `c5b2119` (initial scaffold), `60aefae` (README) + subsequent fixes in this session
- `.gitignore`: skips `.venv/`, `db.sqlite3*`, `media/`, `__pycache__/`, `.env`
- To push to GitHub when internet is available: create empty repo, then
  `git remote add origin https://github.com/<user>/tabulation-app.git && git push -u origin main`

---

## Next actions recommended

1. **Install Django + channels on the Windows server** and run the same e2e script there (this session verified logic in a Linux sandbox; server may have different Python/sqlite3 behavior)
2. **Create admin user, rounds, candidates, judges** via Django shell or admin before event day
3. **Set Brand settings** (pageant name, colors, logo) via admin or MCP server
4. **Test the live board** on an actual tablet on the LAN to verify WebSocket push works in the real network environment
5. **Add a minimal test suite** (`python manage.py test tabapp`) covering scoring, locking, and idempotency
6. **Push to GitHub** once internet is available (local repo has full history)
