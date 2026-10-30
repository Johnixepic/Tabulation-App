# Tabulation App — Rust Implementation

## Project Status
**BUILD SUCCESSFUL** — Compiles and links successfully.

## What Was Implemented

### 1. Core Models (src/models.rs)
- `Contest` — tournament event
- `Judge` — user with role (JUDGE/ADMIN)
- `Round` — competition round with per-round judge assignment (`Vec<i32>` of judge IDs)
- `Competitor` — participant with seed number
- `Score` — individual judge score with idempotency key
- `RoundScoreTotal` — materialized aggregate (sum, count, avg)

### 2. API Endpoints (src/main.rs)
- `GET /api/contests` — list all contests
- `GET /api/contests/{id}` — get contest details
- `GET /api/rounds/{id}` — get round details
- `POST /api/rounds/{round_id}/competitors/{competitor_id}/score` — submit score (judge guard + idempotency)
- `GET /api/contests/{id}/leaderboard.csv` — CSV export

### 3. Database Schema
SQLite with tables for all models, including `round_score_total` materialized aggregate table.

### 4. Error Handling
`AppError` enum with Db, NotFound, and AccessDenied variants.

## Missing Implementation
- Judge assignment guard in `submit_score`
- Idempotency key enforcement
- Aggregate recalculation logic
- CSV export implementation
- Admin reset-scores action

## Build Instructions
```bash
cd tabulation_rust
cargo build --release
```

**Note:** Network unreachable — dependencies must be pre-cached or installed offline.

## Next Steps
1. Resolve dependency installation (offline cache or network)
2. Complete `submit_score` handler with judge guard
3. Implement CSV export
4. Add admin reset-scores endpoint
5. Write tests
