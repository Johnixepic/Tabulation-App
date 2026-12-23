# Tabulation App: Agent Handbook

This file is the canonical navigation document for AI agents and human contributors.
Read it first when entering this project. It supersedes any stale comments in code.

---

## Project Identity

**What it is:** A LAN-hosted Django app for real-time pageant scoring. Judges on the same
network enter scores from their phones/laptops; a live leaderboard ranks candidates instantly.
No internet required at runtime.

**Origin:** Replaced `Miss Totolan.xlsx` (see project root). Source of truth for scoring rules
is the Excel file; it defined the five-round model, max scores, and ranking logic.

**Status:** Core stack verified end-to-end (2026-09-02). Ready for LAN deployment. P0 gaps
remain; see `MISSING_FEATURES.md`.

---

## Quick Reference

| Item | Value |
|------|-------|
| Framework | Django 5.1 + Channels |
| Database | SQLite (WAL mode, busy_timeout=5000) |
| Port | **2105** (fixed event port; `TABULATION_PORT` override only if unavoidable) |
| Python | 3.10+ |
| OS target | Windows (primary), Linux/Arch (fallback) |
| No Docker | Deliberate decision |
| Auth roles | `admin` (staff, full control) + `judge` (guest, score entry) |
| Scoring rule | Round avg = mean of judge inputs; grand total = sum of five round averages; rank descending, tie-break by candidate number |

---

## File Map

```
Tabulation App/
├── config/                 # Django project settings
│   ├── __init__.py
│   ├── asgi.py             # ASGI entry: HTTP + WebSocket
│   ├── settings.py         # All settings; read before editing
│   ├── urls.py             # Root URLs (admin + tabapp)
│   └── wsgi.py
├── tabapp/                 # Main Django app
│   ├── admin.py            # Admin registration for all models
│   ├── broadcast.py        # Debounced live-board fan-out + failure reporting (health())
│   ├── consumers.py        # WebSocket consumer (BoardConsumer)
│   ├── models.py           # User, Brand, Candidate, Round, Judge, Score
│   ├── services.py         # Scoring engine (compute_leaderboard)
│   ├── urls.py             # App URLs
│   ├── views.py            # All view functions + forms
│   ├── templatetags/       # Custom template tags
│   │   └── tabapp_tags.py
│   ├── tests/              # Django test suite (272 tests: `python manage.py test tabapp`)
│   ├── templates/          # base, board, login, score_home, score_round, user_settings, admin_*
│   ├── static/tabapp/      # Self-contained CSS + JS + fonts (zero external CDNs)
│   │   ├── css/style.css
│   │   ├── js/board.js     # WebSocket client for live board
│   │   └── fonts/          # inter-var.woff2 (bundled Inter variable font) + material-symbols-rounded.woff2 (icon subset, ~3KB)
│   └── migrations/
├── mcp_server/             # AI branding tools (optional, requires fastmcp)
│   ├── __init__.py
│   ├── branding_mcp.py     # MCP tools: get_settings, set_pageant, set_palette, update_logo
│   └── run.py
├── packaging/
│   └── windows/
│       ├── entry.py        # frozen-binary bootstrap (mirrors setup.sh) + daphne serve
│       ├── TabulationApp.spec      # PyInstaller one-dir spec (also smoke-built on Linux)
│       └── TabulationLauncher.spec # same flow for launcher.py -> TabulationLauncher.exe
├── launcher.py             # all-in-one entry: install/update/serve/status/close/firewall
│                           #   (pure stdlib; replaces setup*/update*/TabulationApp.*; compiles to exe)
├── .scratch/tabulation-app/  # Research & issue tracker (markdown)
│   ├── map.md              # Wayfinding map: decisions and architecture notes
│   ├── issues/             # Per-ticket research files (01–18)
│   └── research/           # Deep-dive research docs
├── README.md               # Project overview + quick start
├── MANUAL.md               # User manual for event staff (admin/judge workflows)
├── RUNBOOK.md              # Operations: deploy, auto-start, pre-event checklist
├── DESIGN_SPEC.md          # Architecture + bug register (authoritative design doc)
├── MISSING_FEATURES.md     # P0/P1 feature gaps with implementation specs
├── CODEBASE_REVIEW.md      # Full audit log: bugs found and fixed this session
├── docs/                   # ARCHITECTURE, API, DATABASE_SCHEMA, DEPLOYMENT, SETUP
├── requirements.txt        # Python dependencies
├── scripts/                # firewall.sh (LAN firewall helper) + setup-firewall-access.sh (one-time sudoers) + make-bundle.sh (offline install zips) + build-windows-binary.sh (PyInstaller one-dir zip; CI builds the real Windows artifact)
│   ├── tests/firewall_test.sh  # stubbed-ufw harness for firewall.sh (no root needed)
│   └── windows/            # firewall.ps1: LAN helper mirroring firewall.sh via LocalSubnet rules; wrapped by TabulationApp.bat (startup + status/close modes)
├── .github/workflows/      # ci.yml (test suite + firewall harness on push/PR) + release.yml (tag-gated: tests → windows-binary build+smoke-run → VERSION check → GitHub Release with binary asset)
├── VERSION                 # single source of truth for the release version; shown in admin dashboard footer
├── setup.sh / setup.bat    # Idempotent one-shot installer: venv → deps (stamp-skipped) → .env → migrate → collectstatic → admin account
├── update.sh / update.bat  # Updater: git pull --ff-only → setup → restart NSSM/systemd service (or launcher-restart hint)
├── TabulationApp.sh        # One-shot launcher (Linux/macOS): setup → firewall → daphne
├── TabulationApp.bat       # One-shot launcher (Windows): same flow
├── manage.py               # Django management script
├── db.sqlite3              # SQLite database (gitignored)
└── .env                    # Environment variables (gitignored; DO NOT commit)
```

---

## Core Architecture

### Data Flow

```
Judge device ──HTTP POST──► score_submit (views.py)
                              │
                              ├─ validate: round not finalized
                              ├─ validate: judge assigned to round (P0-1, when implemented)
                              ├─ update_or_create Score (idempotent)
                              └─ schedule_broadcast(leaderboard)  # tabapp/broadcast.py, debounced
                                   │  compute_leaderboard() via services.py; failures logged +
                                   │  counted in health() (dashboard banner), never silent
                                   └──WebSocket──► board clients
```

### Key Models (from `tabapp/models.py`)

| Model | Purpose |
|-------|---------|
| `User` | Extends AbstractUser; role = admin or judge |
| `Brand` | Singleton: palette, pageant name, slogan, logo, board_public flag |
| `Candidate` | Contestant: number (unique), name, email, active flag |
| `Round` | Scoring round: name, max_score, order, finalized lock |
| `Judge` | Named judge identity (name, email); scores are attributable |
| `Score` | Individual score entry: judge, candidate, round_field, value, audit trail |

### Scoring Engine (`tabapp/services.py::compute_leaderboard`)

1. Fetch all active candidates and all rounds.
2. For each candidate, compute per-round average from Score log (Django `Avg`).
3. Sum round averages → grand total.
4. Sort descending by grand total; tie-break by candidate number ascending.
5. Assign rank 1..N.
6. Return list of `{candidate, number, name, rounds: [{round, avg, max}], grand_total, rank}`.

**Idempotency:** `Score` has a unique constraint on `(round_field, candidate, judge)`.
`update_or_create` in `score_submit` makes repeated submissions safe.

---

## Development Conventions

### Adding a new round

1. Add row via Django admin (or script): name, max_score, order.
2. No code change needed: the scoring engine reads rounds dynamically.

### Adding a new judge

1. Create user via admin with role=`judge`.
2. Create Judge record with matching name/email.
3. Judge logs in with their user account.

### Changing the brand palette

1. Via the UI: Event Settings (`/manage/settings/`) → theme manager → **Apply** on a saved
   `ColorTheme` (copies its palette onto `Brand.palette`).
2. Via Django admin: Brand settings → edit palette JSON.
3. Via MCP server: `set_palette(primary="#...", accent="#...")` tools.
4. CSS variables (`--primary`, `--accent`, etc.) update live on all screens; no restart needed.

### Running locally

```bash
python -m venv .venv && .venv/bin/activate
pip install -r requirements.txt
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver 0.0.0.0:2105
```

Or use the one-shot launchers (full idempotent setup → daphne on 2105):
`./TabulationApp.sh` (Linux/macOS) or `TabulationApp.bat` (Windows). See RUNBOOK.md.

### Production (.env on server)

```
DJANGO_SECRET_KEY=<32-char random string>
DJANGO_DEBUG=0
DJANGO_ALLOWED_HOSTS=<LAN-IP>,127.0.0.1
```

---

## Known Gaps (see MISSING_FEATURES.md for full specs)

| ID | Feature | Priority | Status |
|----|---------|----------|--------|
| P0-1 | Per-round judge assignment | P0 | Done (commit 13f32d5); guarded in score_submit, tested |
| P0-2 | Production hardening (.env) | P0 | Done (dotenv + settings); see RUNBOOK.md |
| P0-3 | LAN integration test | P0 | Pending real hardware test; checklist in MISSING_FEATURES.md |
| P0 | Two-stage competition (Prelims → Finals) | P0 | Done: opt-in via `Brand.two_stage_enabled` (default off: single stage, every round on one board); when on, `Round.stage` splits rounds; top N (`Brand.finalist_count`, default 3) advance via "Advance Finalists"; `Brand.carryover_percent` folds Stage 1 totals into finals ranking; Stage 2 scoring restricted to the announced cast; `/board/?mode=final` = Finalists board, `/results/` announces the winner; tested (`test_two_stage.py`) |
| - | Data export (CSV) | P1 | Done (`export_scores` view); tested |
| - | Reset all scores button | P1 | Done (view + `reset_scores --yes` command); resets the finalist cast too; tested |
| - | Django test suite | P1 | Done: 272 tests in `tabapp/tests/`; run `python manage.py test tabapp` |
| - | Responsive design (phone/tablet/desktop) | P2 | Done: ≤900px the chrome switches to the Icon Rail + Dock's mobile form — a persistent bottom dock plus a compact top strip whose burger opens the full "All pages" grid sheet (backdrop, close button, Escape and choosing a page close it — `nav.js`); every table sits in a `.table-wrap` horizontal scroller; pinch-zoom allowed (viewport meta); modals capped at 86vh; safe-area insets for notched phones; tested (`ResponsiveLayoutTests`, `test_page_chrome.py`) |
| - | Page chrome consistency | P2 | Done: `brand` + `css_vars` injected app-wide via `tabapp/context_processors.py` (admin screens used to fall back to "Pageant Tabulation" and drop the palette); `/results/` carries the sidebar nav (staff menu; Scoreboard-only for anonymous big screens); My Settings link highlights `active` on its own page; buttons share one control sizing system (42px primary / 34px compact desktop, 44px touch targets ≤900px; `.btn-sm` defined; matching inputs/board tabs/mode toggle), one subtle hover (lift + shadow, brightness/tint per variant) and never underline; chrome is Icon Rail + Dock (desktop: 74px fixed icon rail expanding on hover/focus to 254px with two-line clamped title + tooltip, nav labels, user/theme footer; mobile: bottom dock + All pages sheet); per-page actions (Logout/Print/Advance Finalists) render in a `.page-actions` row above content; tested (`test_page_chrome.py`) |
| - | Empty-state board UI | P2 | Done: empty-state row in board.js render + results/activity empty states; tested |
| - | Broadcast debouncing | P2 | Done (~200ms debounce timer in `tabapp/broadcast.py`); submitter gets fresh board synchronously; tested (`test_debounce.py`) |
| - | Broadcast failure reporting | P2 | Done: failed broadcasts never go silent — logged at ERROR + counted in `health()`, banner on `/manage/dashboard/`, auto-clears on next success; no retry queue (board heals via next write / WS reconnect / finals polling); tested (`test_broadcast.py`) |
| - | Judge progress matrix | P2 | Done (`admin_progress`, `/manage/progress/`); tested |
| - | Score activity feed | P2 | Done (`admin_activity`, `/manage/activity/`); tested |
| - | Printable final results | P2 | Done (`final_results`, `/results/`) with print CSS + podium; tested. Print sheet is theme-proof: the `@media print` palette reset matches `body.theme-*` specificity so Midnight no longer prints faint gray on white paper; `@page` margins, repeating table headers across pages, uppercase column heads, best-cell ring as outline (box-shadows don't print) |
| - | Round lock/unlock safeguards | P2 | Done: `finalize_round` is POST-only with explicit `action=lock\|unlock`; UI confirms before unlocking; tested |
| - | Board auto-refresh resilience | P2 | Done: parallel-socket guard, fast recovery on `visibilitychange`/`online`, stale-socket drop in board.js; **always-on HTTP freshness poll** under the WS feed (prelims 10s / finals 2.5s) so a silently dead socket self-heals, plus an honest status chip — green on any successful render, amber "stale — retrying" after 3 consecutive failures with transition-only console logs; consumer has no `receive_json` override (stray WS frames are no-ops, never recompute triggers) |
| - | Event archive (snapshot) | P2 | Done (`archive_event` command): read-only JSON + CSV snapshot incl. final leaderboard; tested |
| - | Judge standings isolation | P1 | Done: judge UI has no board links; `/board/`, `/results/`, `/board/data/` and the WS group block authenticated judges even when `board_public` is on (`_standings_open_to` in views.py); tested |
| - | Round descriptions for judges | P1 | Done: `Round.description` (migration 0005), editable in admin Rounds modal, shown on judge score-home cards and round page; tested |
| - | Minimum score per round | P2 | Done: `Round.min_score` (migration 0009, default 0 = off); input floor enforced in `score_submit` (`min ≤ value ≤ max`, non-numeric → `"invalid score value"`), admin Rounds modal field with min ≤ max guard, shown on judge screens; ranking math untouched; tested (`MinScoreTests`) |
| - | Auto-incrementing numbers/orders | P2 | Done: admin add-modals pre-fill the next candidate number / round order via server-computed `next_number`/`next_order` (max + 1); fixes broken template defaults that always showed 1; tested |
| - | Board shows candidate # + name | P2 | Done: board.js renders number/name columns (HTML-escaped); header cols added in board.html |
| - | Admin-editable event name | P1 | Done: Event Settings page form (`pageant_name`/`slogan`/board_public POST branch in `admin_settings` view); printed Final Results sheet is headed by the event name, even in the empty state; blank names rejected (previous kept) |
| - | Best-per-category highlight on board | P2 | Done: `compute_leaderboard` flags `best_rounds`/`best_total` per row (ties highlighted, unscored columns stay plain); `td.best` = orange wash + accent ring + bold; `/results/` flags the same cells via the `flagged_rounds` template filter (zip of rounds × best_rounds); tested (`BestHighlightTests`) |
| - | Top-3 medal row tints (board + results) | P2 | Done: rank 1 = gold wash (`.leader`), rank 2 = silver, rank 3 = bronze (`.podium-2/3`) — one rule set shared by `/board/` (board.js assigns the classes) and `/results/` (final_results.html emits them per rank); literal rgba so they render on any theme; print sheet stays clean (`td { background: transparent }`, best cells get an outline ring instead of the inset shadow) |
| - | Sticky sidebar | P3 | Done: `.sidebar` is `position: sticky` under the navbar (`align-self: flex-start` + `max-height` so long navs scroll internally); CSS-only |
| - | Self-service password change (staff only) | P1 | Done: Password card on `/settings/` for staff accounts (`is_staff`; judges get no card and a hand-crafted POST is rejected): current-password check via `authenticate`, match check, then Django's `validate_password`; second form on the same route, dispatched by its own fields so theme POSTs never enter it; tested (`PasswordChangeTests`) |
| - | Admin judge password recovery | P1 | Done: Reset (key icon) on `/manage/judges/` opens a modal → POST-only staff-guarded `reset_judge_password`; blank field auto-generates a readable password shown once in the success flash (typed ones are never echoed); old password invalidated. Judges have no self-service rotation, so re-running the reset is how a judge's password changes later; tested (`test_judge_password_reset.py`) |
| Firewall auto-setup / post-event lockdown | P1 | Done: `scripts/firewall.sh` (`setup`/`close`/`status`/`check`): idempotently opens TCP **2105 scoped to this machine's LAN subnet(s)** (prefix read from live interfaces), **replaces stale rules** that don't cover the server's own IP (the 192.168.0.x-vs-192.168.1.x trap; self-heals at every launcher start); `close` deletes all :2105 allow rules after the event; widen deliberately via `TABULATION_FIREWALL_CIDR=<net/bits>`. Launcher runs it passwordless at startup after one-time `sudo bash scripts/setup-firewall-access.sh` (scoped sudoers + `/usr/local/bin/tabulation-firewall`). Logic covered by stubbed harness `scripts/tests/firewall_test.sh` (no root needed); live root run pending. Windows counterpart: `scripts/windows/firewall.ps1` (LocalSubnet-scoped, idempotent) folded into `TabulationApp.bat`; the launcher checks at every startup and opens the port via one UAC prompt when closed; `TabulationApp.bat status|close` for checks and post-event lockdown (real-hardware test pending) |
| Device connection page + event-night docs | P1 | Done: `/connect/` (ungated: exposes only the server's own address, works even when `board_public` is off) shows the login URL as this request arrived + copy button (execCommand path for plain HTTP) + 3 steps + troubleshooting; RUNBOOK §Event Night checklist + Windows firewall table; MANUAL judge-connection blurbs; tested (`test_connect.py`) |
| One-shot install + updates | P1 | Done: `setup.sh`/`setup.bat` (idempotent: venv, deps with requirements-hash stamp so re-runs are fast/offline-safe, `.env` generation with random key, migrate, collectstatic, auto-created admin account); `update.sh`/`update.bat` (`git pull --ff-only` → setup → NSSM/systemd restart or launcher hint). Launchers delegate to setup; `.gitattributes` pins `*.bat` to CRLF. Linux paths live-tested; Windows batch untested on real hardware |
| Release + offline bundle | P1 | Done: `VERSION` file (single source of truth) + `app_version` template tag shown in admin dashboard footer; `scripts/make-bundle.sh` builds zero-internet zips (`linux` / `win64 [pyver]` cross-target, wheels vendored; setup detects `vendor/` → `--no-index` install); CI runs the suite on push/PR; Release workflow gates `v*` tags: tests → tag==VERSION → GitHub Release (source zipball = git-less install). Both bundle targets live-built OK |
| Windows binary release | P1 | Done: PyInstaller one-dir builds (`packaging/windows/{entry.py,TabulationApp.spec}` + `launcher.py,TabulationLauncher.spec`), built on windows-latest by the Release workflow, smoke-run there, attached as `TabulationApp-<VERSION>-windows-x64.zip` **and** `TabulationLauncher-<VERSION>-windows-x64.zip`; frozen-mode paths via `TABULATION_APP_DIR`/`TABULATION_BUNDLE_DIR`; first-run bootstrap mirrors setup.sh (random-password admin printed to console). Launcher exe also covers install/update/status/close/firewall in one file; WinBoat verification checklist in RUNBOOK.md. v1.1.0 assets live; real-hardware Windows run still pending user test |
| Multiple admin accounts | P1 | Done: Role selector on the Judges page (`/manage/judges/`) creates additional staff admins — `role="admin"` + `is_staff=True` set consistently, never a superuser; unrecognized role values fall back to judge; promote/demote existing accounts via the same form. Self-lockout guards: an account can't change its own role or delete itself; the root superuser can't be deleted from that page. Login routing accepts either staff flag so no dead-end redirects. Tested (`test_multiple_admins.py`, 13 tests) |

---

## Decision Log

All major decisions are recorded in `.scratch/tabulation-app/issues/` and summarized in `map.md`.
Key decisions:

- **Single-event app** (not multi-tenant): one pageant at a time, archived when finalized.
- **Hybrid auth**: admin (staff) + judge (named guest accounts).
- **Multiple admins are opt-in via the account page**: the `/manage/judges/` form carries a Role
  selector (Judge/Admin). An Admin account gets `role="admin"` + `is_staff=True` — every staff gate
  checks `is_staff`, login routing accepts either flag — and is never a superuser (the `/manage/`
  pages are all they need; Django's console stays untouched). Unrecognized role values fall back to
  judge, so a crafted POST can't invent privileges. Self-lockout guards: an account cannot change its
  own role or delete its own row; the root superuser cannot be deleted from that page. Admins keep a
  Judge identity (that's how the page lists them), but staff-linked Judge rows are **not scoring
  judges**: `_assignable_judges()` in views.py excludes them (`user__is_staff=True`) from the round
  picker, the progress matrix, and both `rnd.judges.set()` paths (a crafted POST can't re-add them);
  unlinked rows (`user=None`) stay visible, and an admin's existing scores still count on the board.
  **Unlinked entries** (Judge rows with `user=None`, e.g.
  seeded before accounts existed) now surface a "No login" pill; granting Admin to one requires a
  password — the save creates the linked account with the chosen role instead of silently dropping the
  pick (old bug), and any password on such a row links it at judge level. Tested
  (`test_multiple_admins.py`).
- **WebSocket for live board**: Channels + InMemoryChannelLayer; plain HTTP for score writes.
- **SQLite with WAL**: not NFS/SMB; busy_timeout=5000ms for concurrency safety.
- **No Docker**: user decision; deploy via NSSM (Windows) or systemd (Linux).
- **Port 2105 via daphne**: ASGI (HTTP + WebSocket) in one process; runserver only for dev. Fixed
  event port, known to all staff/docs; `TABULATION_PORT` env override exists but should stay unused.
- **Per-user appearance settings** (`User.theme` + `User.text_size`): applied as `<body>` classes
  (`theme-dark`, `textsize-large`) so they win over brand-palette `:root` inline vars. Atomic POST
  validation in `user_settings`: one bad field changes nothing. The navbar also carries a quick
  light/dark toggle (sun/moon icons) that POSTs `toggle_mode` to `/settings/`: it flips the theme to
  its family partner (`User.DARK_PARTNERS`; Guild ↔ Midnight, Sapphire ↔ Sapphire Night, …; unknown
  slugs fall back to Midnight), so judges can switch modes from any screen without losing the hue.
  The "Welcome, `<username>`" greeting sits in the navbar's
  **left** corner (`.navbar-side`, beside the logo; hidden ≤900px like before).
- **Password change is staff-only self-service; judge passwords are admin-managed**: a second form
  on `/settings/` rotates the caller's own password — but only for `is_staff` accounts (judges see
  no card, and a hand-crafted POST from a judge is rejected with "managed by the event admin");
  the view dispatches on the presence of `current_password` so the theme POST and password POST stay
  independent on one route. Current password verified via `authenticate`, new one via Django's
  `validate_password` (min 6, not all-numeric, not common). Initial passwords (setup's random
  admin password, the seeder's judge default) are flagged for pre-event rotation in RUNBOOK §4 —
  no credentials are published in the docs. **History (2026-12-10):** the form
  originally covered every role; an admin-side reset was first rejected ("force-reset invites
  sharing temp creds over chat"), then shipped as staff-only `reset_judge_password` (POST-only,
  `/manage/judges/<id>/reset-password/`) because a judge who forgets their login had no recovery
  path — revealing the *current* password is cryptographically impossible (Django hashes one-way).
  It sets a typed or auto-generated password (`generate_password()`: 3 syllables + 2 digits, no
  ambiguous glyphs); a generated one is shown exactly once in the success flash for handover, never
  persisted or re-displayed; typed passwords are never echoed back. **Final stance (same day, user
  request):** judge self-service rotation was removed — a judge's password changes only by running
  the admin reset again. Tested (`test_judge_password_reset.py`, `PasswordChangeTests`).
- **Standings are staff-only by account, public-by-flag for anonymous screens**: `Brand.board_public`
  opens `/board/`, `/results/` and the WS feed to *anonymous* devices (event-night big screens);
  authenticated judges are always blocked (`_standings_open_to` in views.py, close code 4403 in
  consumers.py). Judge UI carries no board links at all.
- **`/connect/` is deliberately ungated**: it exposes zero event data (only this server's own
  address, taken from the arriving request's Host header), so any device can reach it even when
  `board_public` is off; judges need the login URL regardless of the big-screen flag. QR codes
  were considered and dropped: no outbound network in dev/CI to vet a library, and a hand-rolled
  encoder can't be scanner-verified; a big tappable URL + copy button (execCommand path, since
  LAN is plain HTTP) covers the same job. Windows firewall mirrors `firewall.sh` semantics via the
  built-in `LocalSubnet` keyword (follows DHCP automatically; no stale-subnet trap to self-heal).
- **Round descriptions**: optional admin-written guidance (`Round.description`) surfaced on both
  judge score-entry screens; edited through the Rounds modal (JSON round map avoids attribute escaping).
- **Two-stage competition is opt-in**: `Brand.two_stage_enabled` (default **off**; most events run a
  single stage). Off: every round counts on the one board, no cast concept anywhere (`?mode=final`
  falls back to prelim, Advance Finalists rejects, stale finalist flags hidden). On: `Round.stage`
  (1=Prelims, 2=Finals); the admin announces the top N Stage 1 candidates as finalists
  ("Advance Finalists" on `/board/`, POST-only, re-runnable until any Stage 2 score exists; after
  that the cast is frozen). `Brand.carryover_percent` (default 0) folds that % of each finalist's
  Stage 1 total into their finals ranking; `Brand.finalist_count` (default 3) sets cast size.
  Stage 2 rounds are scorable by finalists only (server-side, both form + JSON paths).
  Two boards share `/board/`: default = Stage 1 reference (all candidates, crown icon badges the cast),
  `?mode=final` = Finalists board (carryover column, medals, winner). `/results/` switches to the
  finals sheet once a cast exists. Score reset (view + command) clears the cast too.
- **Default theme = Programmers Guild palette** (tinted canvas `#f5f6f8`, white card surfaces,
  `#111827` structure, `#f97316` accent; four color tiers: canvas / surface / surface-2 / accent);
  **18 curated themes total — nine light/dark families**: `User.theme` slug doubles as the CSS hook
  (`body.theme-<slug>` blocks in style.css). Every dark theme (Midnight + eight `<hue>-night`) also
  carries class `theme-night`, which supplies the shared dark chrome (black-based shadow, light
  text/muted/good/bad, surface-colored navbar); hue blocks only override palette vars. The
  `body_classes` tag emits both classes for every non-default theme, so each user's pick overrides
  the brand palette per account. Inter bundled locally (`fonts/`); no CDNs.
- **Event colors are manageable theme rows, not hardcoded presets**: `ColorTheme` (name + six-swatch
  hex palette: primary/accent/bg/surface/surface-2/text; migration 0013) lives on Event Settings with
  create/edit/apply/delete dispatched by `theme_action` on the existing `admin_settings` POST route.
  Migration 0014 seeds Guild/Midnight/Emerald/Royal with honest style.css values (the old "Default"
  swatch was actually Midnight's colors). **Apply copies** the palette onto `Brand.palette` — no FK, so
  deleting or editing a theme never mutates an applied event; `Brand` stays the source of truth for
  anonymous screens and default-theme users. Per-swatch hex validation (3/6-digit accepted, lowercased,
  shorthand expanded so `<input type=color>` round-trips); `clean()` + poison-resistant
  `palette_items()` guard hand-mangled rows. The old preset-swatch JS and the `save_theme` JSON
  endpoint were removed wholesale. Tested (`test_theme_manager.py`).
- **Brand chrome is injected, not passed**: `tabapp/context_processors.py` puts `brand` + `css_vars` on
  every render, so the event name and palette can't be forgotten on a screen (admin pages used to
  drift to "Pageant Tabulation"). Views passing them explicitly override with the same data. Buttons share
  one hover language — subtle lift + shadow, brightness for solid variants, surface tint for ghost — and
  never underline.
- **Chrome = Icon Rail + Dock** (chosen from the A/B/C chrome prototype round, Dec 2026; replaced
  the earlier D+G Split Masthead/Drawer): desktop renders a fixed 74px left `.masthead` icon rail
  (logo, nav links via the existing `sidebar_content` blocks, My Settings, and a footer with the
  username + light/dark toggle) that expands to 254px on hover/focus. The brand text column is
  locked to the expanded 226px width and clamped to two lines (`-webkit-line-clamp: 2`) with the
  full name in a `title` tooltip, so the rail reveals pre-laid-out text as it opens — long event
  titles never reflow/snap mid-animation. Per-page actions (the existing `navbar_actions` blocks:
  Logout, Print, Advance Finalists, live status) stay in a right-aligned `.page-actions` row at
  the top of the content column. ≤900px the nav becomes a persistent bottom dock; a compact sticky
  `.mobile-strip` carries the burger + ellipsised event name and opens the two-column "All pages"
  grid sheet over the dock (backdrop, close button, Escape, resize or choosing a link closes it;
  `nav.js` toggles `body.nav-open`). Pages with no nav destinations (login/connect) hide the burger
  and empty dock via `nav.js`. Login/connect use `.auth-shell` and render a branding-only rail
  (empty `sidebar_content`). Print CSS hides `.masthead`, `.mobile-strip`, `.nav-backdrop` and
  `.no-print`. This round also folded in the shared control sizing system: `.btn` 42px / `.btn-sm`
  34px / inputs 42px on pointer screens, all 44px on ≤900px; `.btn-sm` was previously undefined so
  table row actions rendered oversized.
- **UI icons are bundled Material Symbols Rounded, not emoji**: every interface glyph (sidebars,
  buttons, medals, crown badges) renders from `fonts/material-symbols-rounded.woff2` — a pyftsubset
  of the full font cut to the 17 codepoints in use (~3KB vs 385KB). Direct PUA codepoints only
  (verified against the font's own cmap); no ligatures, since the font's GSUB has no usable type-4
  lookups — markup stays `&#xNNNN;` entities so there is zero encoding fragility. Classic Material
  Icons was rejected: corrected extraction shows it lacks crown/trophy/monitoring glyphs. Top-3
  medals are one `military_tech` glyph tinted `.m1/.m2/.m3` (gold/silver/bronze); the progress-matrix
  ✓ moved from a server string into template markup (`c.level == "full"` → check icon). To add an
  icon: subset the full woff2 with `--unicodes` for every codepoint in use, then reference it as
  `<span class="icon" aria-hidden="true">&#xNNNN;</span>` (JS uses `"\uNNNN"` strings). Zero CDNs —
  same rule that bundled Inter locally.
- **Windows ships as a PyInstaller binary, not just source**: one-dir build (`TabulationApp.exe` +
  `_internal/`), built on windows-latest in CI (a Windows exe can't be cross-built from Linux) and
  smoke-run there before attaching to the release; the identical spec is smoke-built locally on Linux
  to validate `packaging/windows/entry.py`. Frozen mode: entry.py exports `TABULATION_APP_DIR`
  (writable: `.env`, db, staticfiles/, media/; next to the exe, `%LOCALAPPDATA%` fallback) and
  `TABULATION_BUNDLE_DIR` (read-only templates/static/VERSION); settings.py honours both only when set.
  Bootstrap mirrors setup.sh (random-key `.env`, migrate, collectstatic, `admin` with a **random**
  password printed to console + saved as `ADMIN_INITIAL_PASSWORD`). `AUTOBAHN_USE_NVX=0` is forced in
  entry.py; autobahn's bundled C accelerator reads `.c` sources at import time and end-user machines
  must never compile at runtime; the pure-Python codecs are plenty for LAN board traffic.
- **Rust/Tauri experiment removed (2026-12-11):** the abandoned `tabulation_rust/` backend and
  `src-tauri/` desktop wrapper were deleted along with every doc reference (ARCHITECTURE.md rewritten
  Django-only; SETUP.md/DEPLOYMENT.md/manual.html/.gitignore excised), the `package.json` frontend stub,
  `_boot.log`, and the orphan root `tabulation.db`. Because `tabulation_rust/target/` build artifacts
  (~1.4GB across 3,534 files) had been committed historically, git history was rewritten with
  `git filter-branch` to strip only that path — every commit hash and tag (v1.0.0–v1.2.0) changed, so a
  force-push of master + tags was completed 2026-12-23 (master `944507e`; stale
  v1.0.0–v1.2.0 Windows release assets deleted). The app remains pure Django + Channels;
  nothing in Python code, scripts, or CI ever referenced the Rust tree.

- **Setup-workflow prototypes (round 2, throwaway, 2026-12-23):** four read-only explorations of
  faster event setup + fairness auditing, gated behind `TABULATION_SETUP_PROTO=1`
  (`settings.SETUP_PROTOTYPE`) and `?variant=A|B|C|D` — A Guided Setup Wizard
  (`/manage/dashboard/?variant=A`), B Bulk Roster Paste (`/manage/candidates/?variant=B`),
  C Round Blueprint Matrix (`/manage/rounds/?variant=C`), D Fairness & Integrity Audit
  (`/manage/progress/?variant=D`). No writes; flag off (default) renders the normal production
  pages with zero prototype markup/static. Files: `tabapp/setup_prototype.py`,
  `tabapp/static/tabapp/css/setup_proto.css`, `tabapp/static/tabapp/js/setup_proto.js`,
  `tabapp/templates/admin_*_proto_*.html`, `setup_proto_variant` in
  `tabapp/context_processors.py`, `_setup_variant()` branches in `tabapp/views.py`, switcher/static
  hooks in `base.html`. Delete all of these when the winning direction is folded into production.

- **Post-event polish sprint (2026-12-23):** Event Settings now hosts Export CSV +
  confirm-guarded Reset; logo/background uploads PIL-validated with 8 MB cap; invalid
  two-stage numbers are rejected atomically with honest errors; unassigned judges are
  flagged on score home and redirected from the round form; zero-round events show an
  empty board/results state (no fabricated 0.0 rankings); malformed non-integer pks
  return 404; delete endpoints are DELETE-only; `advance_finalists` and `admin_judges`
  multi-writes are atomic; dead `GrandTotalLog` (migration 0015) + `round_active()`
  removed; progress matrix numerator/totals count active candidates only; debounce
  tests are deterministic. Docs reconciled (`docs/API.md`, `docs/DATABASE_SCHEMA.md`,
  `DESIGN_SPEC.md`, `CODEBASE_REVIEW.md`, `MISSING_FEATURES.md`, `MANUAL.md`). Suite:
  458 tests green.

---

## How to Use This File

- **New agent entering the project:** Read this file first, then `DESIGN_SPEC.md`.
- **Implementing a missing feature:** Read the corresponding ticket in `.scratch/tabulation-app/issues/`, then implement against the spec in `MISSING_FEATURES.md`.
- **Fixing a bug:** Check `CODEBASE_REVIEW.md` for already-fixed bugs; check open issues for known gaps.
- **Deploying:** Follow `RUNBOOK.md` (next section).

---

## MCP Server (`mcp_server/`)

Exposes branding tools to AI agents. Requires `fastmcp` package (not in default requirements).

```bash
pip install fastmcp
python -m mcp_server.run
```

Tools: `get_settings`, `set_pageant`, `set_palette`, `update_logo`.
Security: runs on trusted LAN only; has full DB access. Do NOT expose to public internet.

---

## Agent Autonomy Rules

1. **Never modify `db.sqlite3` directly**: always use Django ORM.
2. **Never commit `.env` or `db.sqlite3`**: both are gitignored.
3. **Always read `MISSING_FEATURES.md` before implementing a new feature.**
4. **Always read the relevant issue file in `.scratch/tabulation-app/issues/` before starting work.**
5. **When adding a model field, run `makemigrations` and `migrate` immediately.**
6. **Scoring engine is the source of truth for ranking**: do not hardcode rankings in views or templates.
7. **Test on real hardware before any live event**: follow the LAN integration test checklist in MISSING_FEATURES.md P0-3.
