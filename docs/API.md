# Tabulation App: API Documentation

## Overview

The Tabulation App consists of two backend services:

1. **Rust Actix-web Backend** (Port 2260): Authentication and core data API
2. **Python Django Backend**: Web interface, scoring, and admin functions

---

## Rust Backend API (Actix-web)

Base URL: `http://<server>:2260`

### Health Check

**GET** `/health`

Returns database connectivity status.

**Response:**
- `200 OK` with body `"Database connected successfully"`
- `500 Internal Server Error` with body `"DB error: <message>"`

### Login

**POST** `/api/login`

Authenticate as admin. Uses hardcoded credentials.

**Request Body (JSON):**
```json
{
  "username": "<your-username>",
  "password": "<your-password>"
}
```

**Responses:**
- `200 OK`: `{"status":"success","message":"Login successful"}`
- `400 Bad Request`: `"Username and password are required"`
- `401 Unauthorized`: `{"status":"error","message":"Invalid credentials"}`

---

## Django Backend API (Web Interface)

Base URL: `http://<server>:8000` (or whatever port Django runs on)

### Public Endpoints (No Authentication Required)

#### Brand Configuration

**GET** `/brand/`

Returns brand palette, pageant name, rounds configuration. Used by the judge client.

**Response (JSON):**
```json
{
  "pageant_name": "Pageant Tabulation",
  "slogan": "",
  "palette": {
    "primary": "#1f6feb",
    "accent": "#f97316",
    "bg": "#0b1020",
    "surface": "#141b2e",
    "text": "#e6edf7"
  },
  "logo": "http://<server>/static/brand/logo.png",
  "rounds": [
    {"id": 1, "name": "Talent", "max": 10},
    {"id": 2, "name": "Interview", "max": 30},
    {"id": 3, "name": "Swimsuit", "max": 25},
    {"id": 4, "name": "Gown", "max": 25},
    {"id": 5, "name": "Production", "max": 10}
  ]
}
```

### Authenticated Endpoints

All require login. Routes by role:
- **Admin** → Live board, brand configuration, round management
- **Judge** → Scoring interface

#### Login / Logout

**GET/POST** `/login/`

Django's built-in login view.

**POST** `/logout/`

Log out the current user.

#### Score Submission

**POST** `/score/submit/`

Submit one judge input for one candidate in one round. Idempotent upsert: re-submitting the same (judge, candidate, round) updates the existing score — it is never duplicated, and an actual value change stamps the audit trail (`edited_at`, `edited_by`). The submitting judge is always the authenticated account: requests must carry the session cookie and the `X-CSRFToken` header. An old `judge_email` body field was once a fallback for "token/script" submits, but no token system ever backed it — anonymous clients could submit as any judge by typing their address — so it was removed; a stray `judge_email` is ignored.

**Request Body (JSON or form-encoded — same field names):**
```json
{
  "round": 1,
  "candidate": 5,
  "value": 8.5
}
```

Malformed or non-object JSON gets `400 {"error": "invalid request body"}`; an empty body is treated as `{}` so fair missing-field errors are reported.

**Responses:**
- `200 OK`: `{"ok": true, "created": bool, "leaderboard": [...]}` — the fresh leaderboard rides along in the response
- `400 Bad Request`: invalid data (`missing field`, `invalid request body`, `invalid score value`, out of range), round finalized, or no judge identity (anonymous / account without a linked Judge profile)
- `403 Forbidden`: judge not assigned to this round; finals scoring restricted to the announced cast
- `404 Not Found`: unknown round or candidate
- `405 Method Not Allowed`: non-POST

#### Round Scoring Screen

**GET** `/score/round/<round_id>/`

Render the scoring interface for a specific round.

#### Score Home

**GET** `/score/home/`

Judge landing page: select a round to score.

#### User Settings

**GET** `/settings/`

Personal appearance & usability preferences (theme, text size) for the logged-in user.

**POST** `/settings/` with form fields:
- `theme`: `guild` (default, Programmers Guild light palette) or `dark` (Midnight)
- `text_size`: `normal` or `large`

Validation is atomic: if either value is invalid, nothing is saved and a flash error is shown.
On success the response is a redirect back to `/settings/` (PRG). Preferences are stored on the
`User` row and applied as `<body>` classes (`theme-dark`, `textsize-large`) on every page.

**Response:**
- `302 Found`: redirect to `/settings/` (both success and validation error)

#### Live Board

**GET** `/board/`

Live rankings: rank, candidate number, candidate name, per-round averages and grand total.
Access rule (`_standings_open_to` in `views.py`): staff always; anonymous viewers only when
`Brand.board_public` is on (event-night big screens); authenticated judges are **never** allowed;
they redirect to `/score/home/`. The WebSocket feed enforces the same rule (close code 4403).

#### Finalize Round

**POST** `/round/<round_id>/finalize/`: staff only, form-encoded body with `action`:

- `action=lock`: lock the round (no further scores accepted)
- `action=unlock`: unlock a previously locked round (judges can score again)

GET never changes state (`405 Method Not Allowed`). An unknown or missing action
changes nothing and returns an error message.

**Response:**
- `302`: redirect to `/board/` with a flash message (lock, unlock, or unknown action)
- `405`: GET request

#### Board Data (Polling Fallback)

**GET** `/board/data/`

JSON snapshot of the current leaderboard, used by the live board when
WebSockets are unavailable. Same gating as `/board/`; returns `403` when not
authorized.

#### Final Results (Printable)

**GET** `/results/`

Winners announcement page: top-3 podium plus the full ranked table with
per-round averages and grand totals. Gated like the live board (staff always,
anonymous viewers once `board_public`; authenticated judges never). Print CSS
(`@media print`) strips the app chrome so it doubles as the printed results
sheet.

#### Judge Progress (Admin)

**GET** `/manage/progress/`

Coverage matrix: per judge × round, how many active candidates are scored
(check icon + count = full / `n / C` partial / `-` none), plus totals and last-activity time.
Staff only; non-staff bounce to `/board/`.

#### Score Activity (Admin)

**GET** `/manage/activity/`

Audit trail of judge inputs, newest first by last touch (edits count), with
new/edited badges; capped at 100 rows. Staff only.

---

## WebSocket / Real-time Updates

The app uses Django's consumer infrastructure (`consumers.py`) for live leaderboard updates. Judges' score submissions trigger real-time rank recomputation and broadcast to the live board. Broadcasts are debounced (~200ms) so rapid successive scores arrive as a single update; the submitting judge always gets the fresh leaderboard synchronously in their HTTP response.

---

## Error Handling

| Status Code | Meaning |
|-------------|---------|
| 200 | Success |
| 400 | Bad request (invalid data, round finalized) |
| 401 | Unauthorized (invalid credentials or not logged in) |
| 403 | Forbidden (insufficient permissions) |
| 500 | Internal server error |
