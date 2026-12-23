# Tabulation App: Design Spec & Bug Register

## Status (2026-12-23)

Core stack verified, full Django test suite green, Icon Rail + Dock chrome shipped, post-event
polish sprint applied. LAN real-hardware verification (P0-3) remains before event day.
`AGENTS.md` is the authoritative current navigation/decision log; this file is the
condensed design spec + historical bug register.

---

## Architecture (locked)

- **Framework**: Django 5.1 + Channels (InMemoryChannelLayer)
- **Server**: daphne (ASGI, HTTP + WebSocket in one process); `runserver` only for dev
- **DB**: SQLite with WAL + `busy_timeout=5000` (server local disk only)
- **Server OS**: Windows primary (PyInstaller one-dir binary + `TabulationLauncher.exe`);
  Linux/Arch fallback (launchers, systemd)
- **Port**: **2105** (fixed event port; `TABULATION_PORT` override exists but unused)
- **Deployment**: `TabulationApp.sh` / `TabulationApp.bat` / frozen exe; NSSM or systemd
  service for auto-start
- **NO Docker** (deliberate)
- **Auth**: hybrid; admin (staff, full control — multiple admin accounts supported) plus
  judge (named guest login account); staff-linked Judge rows never score
- **Scoring model**: round avg = mean of judge inputs; grand total = sum of round
  averages (Stage 1 + Stage 2 when carryover enabled; single-stage default = all rounds);
  rank descending, deterministic tie-break by candidate number
- **Two-stage competition** (opt-in): `Round.stage` 1=Prelims, 2=Finals; `Brand.
  finalist_count`; Advance Finalists atomically sets cast; Stage 2 restricted to cast;
  `Brand.carryover_percent` folds Stage 1 totals into finals
- **Locking**: admin lock/unlock per round (POST-only `action=lock|unlock`); locked
  rounds block scoring (UI redirect + API 400)
- **Validation floors**: `Round.min_score` (0 = off), max enforceable both client and API
- **Edit audit**: `edited_at` / `edited_by` stamped only on real value changes
- **Theming**: brand palette (Event Settings + `ColorTheme` manager, apply copies onto
  `Brand.palette`) → CSS variables; per-user `User.theme` (18 themes, 9 light/dark
  families) + `User.text_size`; quick light/dark toggle in masthead footer
- **Chrome**: Icon Rail + Dock — desktop 74px fixed left rail expanding on hover/focus to
  254px (two-line clamped title + tooltip, nav labels, user/theme footer), page actions row above
  content; mobile ≤900px persistent bottom dock + sticky strip burger opening the "All pages"
  grid sheet (backdrop/close/Escape/link); shared control sizing 42/34px desktop, 44px mobile;
  print CSS strips chrome
- **Static assets**: self-contained, zero external CDNs; bundled Inter variable font +
  Material Symbols Rounded subset; icons as PUA entities
- **Uploads**: candidate photos, logo, background validated with PIL `verify()` and
  8 MB cap
- **MCP server** (`mcp_server/`): optional branding tools for AI agents (requires
  `fastmcp`), trusted LAN only

---

## Bugs found & fixed (historical register)

| # | File | Issue | Fix |
|---|------|-------|-----|
| 1 | `tabapp/models.py` | `ROLE_JUDGE` undefined → NameError at import | Defined role constants |
| 2 | `tabapp/services.py` | `Decimal(0) += float(avg)` TypeError crash | Float accumulator; `float(avg)` |
| 3 | `tabapp/models.py` | `default_palette(self)` called without `self` | Module-scope default function |
| 4 | `tabapp/views.py` | Missing `round_scores` view | Added with finalized guard |
| 5 | `tabapp/views.py` | Template names had `"tabapp/"` prefix | Stripped prefix |
| 6 | `config/settings.py` | Plural `init_commands` ignored by Django | Singular `init_command` |
| 7 | `config/settings.py` | No `TEMPLATES` setting | Added `TEMPLATES` config |
| 8 | `tabapp/views.py` | `redirect("tabapp:score_home")` name mismatch | Fixed URL names |
| 9 | `tabapp/views.py` | `score_submit` accepted locked-round scores | Added finalized 400 guard |
|10 | `tabapp/templates/score_round.html` | Literal `{{ values.c.pk }}` prefills never worked | `get_value` filter |
|11 | `tabapp/templatetags/tabapp_tags.py` | `safejson` missing `import json` | Added import |
|12 | `tabapp/views.py` / `services.py` | Dead `GrandTotalLog` model + `round_active()` helper | Removed (migration 0015) |
|13 | `tabapp/views.py` | Delete endpoints accepted any method | DELETE-only (`405` + `Allow`) |
|14 | `tabapp/views.py` | Multi-write admin actions not atomic | `transaction.atomic()` in `advance_finalists`, `admin_judges` |
|15 | `tabapp/views.py` | Malformed non-integer pk → 500 | `_pk_or_404` → 404; JSON score path catches ValueError |
|16 | `tabapp/views.py` | Background/logo uploads accepted any file/size | PIL + 8 MB validation |
|17 | `tabapp/views.py` | Invalid two-stage settings silently ignored | Atomic validation with honest error messages |
|18 | `tabapp/views.py` / templates | Unassigned judge could fill a sheet then hit 403s | Score-home flags + round page redirect warning |
|19 | `tabapp/services.py` | Zero-round event fabricated 0.0 ranking | Empty board/results state |
|20 | `tabapp/views.py` | R5/R6 progress-matrix inactive-candidate numerator divergence (numerator counted scores from inactive candidates while denominator counted active only → "9 / 8", false green) | Active-candidate-only counts for both cells and totals |

Earlier audit items (incl. mobile layout, safejson, comments hygiene, broadcast
resilience/debounce/health) are recorded in `CODEBASE_REVIEW.md` and `AGENTS.md`.

---

## Known gaps / TODO

- Real-hardware LAN verification (P0-3 in `MISSING_FEATURES.md`).
- Live `.env`: flip `DJANGO_DEBUG=0` before the event (dev machine currently has 1).
- Login has no rate limiting (acceptable for trusted LAN).
- GitHub release assets v1.0.0–v1.2.0 stale Windows zips were deleted 2026-12-23;
  rewritten `master` + tags force-pushed. Future releases build fresh binaries via CI.
- MCP server requires `fastmcp` installed separately.

---

## How to run

```bash
cd "/mnt/WorkDisk/1Projects/Tabulation App"
.venv/bin/python manage.py migrate
.venv/bin/python manage.py runserver 0.0.0.0:2105   # dev only
# Production/event: ./TabulationApp.sh (Linux) or TabulationApp.bat (Windows)
```

Windows auto-start:
```
nssm install tabulation-app "C:\Path\To\TabulationApp.exe"
nssm start tabulation-app
```

Linux auto-start (systemd):
```ini
[Service]
WorkingDirectory=/path/to/Tabulation App
ExecStart=/path/to/.venv/bin/daphne -b 0.0.0.0 -p 2105 config.asgi:application
```

---

## Testing

```bash
.venv/bin/python manage.py test tabapp
```

Full suite green (see `tabapp/tests/`, organized by feature). Run before every deploy.
