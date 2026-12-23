# Tabulation App: Architecture Overview

> Note: an early experiment paired Django with a Rust backend and a Tauri desktop
> wrapper. That experiment was abandoned in December 2026 and removed from the
> repository; the app is pure Django + Channels, served by daphne on port 2105.

## System Diagram

```
┌───────────────────────────────────────────────────────────────┐
│                        Client Layer                           │
│  ┌──────────────┐      ┌──────────────┐      ┌────────────┐   │
│  │  Judge UI    │      │  Admin UI    │      │ Live Board │   │
│  │  (Browser)   │      │  (Browser)   │      │ (Browser)  │   │
│  └──────┬───────┘      └──────┬───────┘      └─────┬──────┘   │
└─────────┼──────────────────────┼────────────────────┼──────────┘
          │ HTTP POST            │ HTTP               │ HTTP + WebSocket
          ▼                      ▼                    ▼
┌───────────────────────────────────────────────────────────────┐
│                   Django Backend (daphne, :2105)              │
│  ┌────────────┐  ┌────────────┐  ┌────────────┐  ┌──────────┐ │
│  │  Views     │  │  Models    │  │  Services  │  │ Consumers│ │
│  │  (HTTP)    │  │  (ORM)     │  │ (Scoring)  │  │ (WS)     │ │
│  └──────┬─────┘  └──────┬─────┘  └──────┬─────┘  └────┬─────┘ │
└─────────┼───────────────┼───────────────┼─────────────┼────────┘
          ▼               ▼               ▼             ▼
┌───────────────────────────────────────────────────────────────┐
│                     Database Layer                            │
│  ┌────────────────────────────────────────────┐               │
│  │  db.sqlite3 (SQLite, WAL mode)             │               │
│  └────────────────────────────────────────────┘               │
└───────────────────────────────────────────────────────────────┘
```

## Component Breakdown

### 1. Django Backend

**Purpose:** The entire application — web interface, authentication, scoring
logic, and real-time updates.

**Technology Stack:**
- Python 3.10+ with Django 5.1 + Channels
- SQLite (WAL mode, `busy_timeout=5000`) for all data
- daphne ASGI server serving HTTP and WebSocket in one process on port **2105**

**Responsibilities:**
- User management (`admin` staff accounts vs. named `judge` guest accounts)
- Pageant configuration (Brand, rounds, candidates, judges)
- Score submission and validation (idempotent writes)
- Live leaderboard computation (`services.py`)
- WebSocket broadcast of the board to connected screens
- Web UI rendering (HTML templates, self-contained static assets — no CDNs)

### 2. Database Layer

A single SQLite database (`db.sqlite3`, gitignored):

- **Brand** — singleton event branding (palette, pageant name, logo, background, board visibility, two-stage settings)
- **ColorTheme** — saved palettes the admin can apply to the brand (copies onto `Brand.palette`)
- **Candidate** — contestants with unique numbers, optional portrait, finalist flag
- **Round** — scoring rounds with min/max score bounds, stage, assigned judges, finalize lock
- **Judge** — named judge identities; scores are attributable; linked 1:1 to a login User
- **Score** — individual score entries; unique on `(round_field, candidate, judge)`
- **User** — auth accounts with role (admin/judge) + per-user theme/text size

## Data Flow

### Score Submission Flow

```
Judge device ──HTTP POST──► score_submit (views.py)
                             ├─ validate: round not finalized
                             ├─ validate: judge assigned to this round
                             ├─ update_or_create Score (idempotent)
                             └─ schedule_broadcast(leaderboard)  # tabapp/broadcast.py, debounced
                                  │  compute_leaderboard() via services.py; failures logged +
                                  │  counted in health(), never silent
                                  └──WebSocket──► board clients
```

1. Judge submits a score via the web interface
2. Django validates the input and round assignment
3. `update_or_create` stores the Score (repeated submissions are safe)
4. `compute_leaderboard()` recomputes per-round averages, grand totals, ranks
   (tie-break by candidate number ascending), and best-per-round flags
5. The board is broadcast to all connected clients over WebSocket

### Authentication Flow

Standard Django session auth against `db.sqlite3`:

1. Client posts credentials to the login view
2. Django validates against the User table (`admin` = staff, `judge` = guest)
3. Staff reach `/manage/` screens; judges only reach score-entry screens
4. Standings (`/board/`, `/results/`) are staff-only by account and public-by-flag
   for anonymous big screens (`Brand.board_public`)

## Key Design Decisions

1. **Single framework:** Django + Channels end to end; the earlier Rust/Tauri
   experiment was removed as abandoned dead weight.
2. **Idempotent scoring:** `Score` has a unique constraint on
   `(round_field, candidate, judge)`; resubmission updates rather than duplicates.
3. **Recomputed aggregates:** the leaderboard is recomputed from raw scores on
   each write, never incrementally updated. (The old unused `GrandTotalLog`
   snapshot model was removed in migration 0015.)
4. **LAN-first:** designed for offline operation on a local network; zero
   external CDNs — fonts, icons, CSS and JS are all bundled locally.
5. **Role-based access:** admin (full control) vs. judge (score entry only).
6. **Single event port:** everything runs behind daphne on port 2105.
