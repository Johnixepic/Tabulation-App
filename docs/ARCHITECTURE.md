# Tabulation App — Architecture Overview

## System Diagram

```
┌─────────────────────────────────────────────────────────────────┐
│                         Client Layer                            │
│  ┌──────────────┐      ┌──────────────┐      ┌──────────────┐  │
│  │  Judge UI    │      │  Admin UI    │      │  Tauri GUI   │  │
│  │  (Browser)   │      │  (Browser)   │      │  (Desktop)   │  │
│  └──────┬───────┘      └──────┬───────┘      └──────┬───────┘  │
└─────────┼──────────────────────┼──────────────────────┼────────┘
          │                      │                      │
          ▼                      ▼                      ▼
┌─────────────────────────────────────────────────────────────────┐
│                      Django Backend                             │
│  ┌────────────┐  ┌────────────┐  ┌────────────┐  ┌──────────┐  │
│  │  Views     │  │  Models    │  │  Services  │  │ Consumers│  │
│  │  (HTTP)    │  │  (ORM)     │  │  (Logic)   │  │ (WS)     │  │
│  └──────┬─────┘  └──────┬─────┘  └──────┬─────┘  └────┬─────┘  │
└─────────┼───────────────────────────────┼─────────────────────┘
          │                               │
          ▼                               ▼
┌─────────────────────────────────────────────────────────────────┐
│                      Rust Backend                               │
│  ┌────────────┐  ┌────────────┐  ┌────────────┐                │
│  │ Actix-web  │  │ SQLx       │  │ SQLite     │                │
│  │ (HTTP API) │  │ (DB Pool)  │  │ (Auth DB)  │                │
│  └──────┬─────┘  └──────┬─────┘  └────────────┘                │
└─────────┼───────────────────────────────────────────────────────┘
          │
          ▼
┌─────────────────────────────────────────────────────────────────┐
│                      Database Layer                             │
│  ┌──────────────────┐      ┌──────────────────┐                │
│  │  tabulation.db   │      │  db.sqlite3      │                │
│  │  (Rust/SQLite)   │      │  (Django/SQLite) │                │
│  └──────────────────┘      └──────────────────┘                │
└─────────────────────────────────────────────────────────────────┘
```

## Component Breakdown

### 1. Rust Backend (Actix-web)

**Purpose:** Authentication and core data API.

**Technology Stack:**
- Rust with Actix-web framework
- SQLx for database access (SQLite)
- CORS enabled for cross-origin requests

**Responsibilities:**
- Admin authentication (`/api/login`)
- Health check endpoint (`/health`)
- Database migrations management

**Port:** 2260

### 2. Django Backend

**Purpose:** Web interface, scoring logic, and admin functions.

**Technology Stack:**
- Python 3.10+ with Django
- SQLite database
- Django ORM for model management
- WebSocket consumers for real-time updates

**Responsibilities:**
- User management (admin/judge roles)
- Pageant configuration (brands, rounds, candidates, judges)
- Score submission and validation
- Live leaderboard computation
- Web UI rendering (HTML templates)

**Port:** 8000 (default Django port)

### 3. Tauri Frontend

**Purpose:** Desktop application wrapper for the tabulation app.

**Technology Stack:**
- Tauri (Rust-based desktop framework)
- Rust backend in `src-tauri`
- Web frontend served from `dist` directory

**Responsibilities:**
- Packaged desktop application for offline use
- Local file system access
- Cross-platform deployment (Windows, macOS, Linux)

### 4. Database Layer

Two separate SQLite databases:

1. **`tabulation.db`** — Used by the Rust backend for authentication
2. **`db.sqlite3`** — Used by Django for all pageant data (candidates, rounds, scores, judges)

## Data Flow

### Score Submission Flow

```
Judge UI → Django View → Score Model → GrandTotalLog → WebSocket Broadcast → Live Board
```

1. Judge submits a score via the web interface
2. Django validates the input (idempotency check: unique judge/candidate/round)
3. Score is stored in the database
4. Leaderboard is recomputed and cached in `GrandTotalLog`
5. Real-time update broadcast to all connected clients

### Authentication Flow

```
Client → Rust Login API → Hardcoded Credentials Check → Success/Failure
```

1. Admin accesses the login endpoint
2. Rust backend validates against hardcoded credentials
3. On success, the admin can access admin functions via Django

## Key Design Decisions

1. **Hybrid Architecture:** Rust for auth API, Django for web interface — allows leveraging each framework's strengths
2. **Append-only Scoring:** Scores are immutable once submitted (idempotent writes prevent duplicates)
3. **Recomputed Aggregates:** Leaderboard is recomputed from raw scores on each write, not incrementally updated
4. **LAN-First:** Designed for offline, local network operation — no internet required at runtime
5. **Role-Based Access:** Admin (full control) vs. Judge (scoring only)
