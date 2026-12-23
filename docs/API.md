# Tabulation App: API Documentation

## Overview

Single Django 5.1 + Channels process serving HTTP and WebSocket on **port 2105**
(Web UI, scoring API, admin, and live board). SQLite (`db.sqlite3`, WAL mode) is the
only database. There is no separate backend service and no external CDN.

Base URL: `http://<server-ip>:2105`

---

## Public Endpoints (no authentication required)

### Login / Logout

- **GET/POST** `/login/` — Django `LoginView` (`StaffOrJudgeLoginView`). Staff/admin
  accounts are redirected to `/board/`; judges land on `/score/home/`. Accepts either
  `is_staff` or `role == "admin"` as staff.
- **GET/POST** `/logout/` — log out and return to login.

### Brand configuration

**GET** `/brand/`

Public palette + rounds config used by client screens:

```json
{
  "pageant_name": "Pageant Tabulation",
  "slogan": "",
  "palette": {
    "primary": "#111827",
    "accent": "#f97316",
    "bg": "#f5f6f8",
    "surface": "#ffffff",
    "text": "#111827"
  },
  "logo": "http://<server>/media/brand/logo.png",
  "rounds": [{"id": 1, "name": "Talent", "max": 10}]
}
```

### Connect helper

**GET** `/connect/`

Deliberately ungated "how do I connect?" page showing this server's address (from the
request Host header), copy button, and troubleshooting steps. Exposes no event data.

---

## Authenticated endpoints

All require a logged-in session (`@login_required` unless noted).

### `GET /` — role router

Staff/admin → `/board/`; judges → `/score/home/`; anonymous → `/login/`.

### Score entry (judges)

#### `GET /score/home/`

Judge landing page: cards for each scorable round. Rounds whose assigned-judge list
does not include the logged-in judge show **Not assigned** and no scoring link. In
two-stage mode, Stage 2 rounds stay hidden until finalists are announced.

#### `GET /score/round/<round_id>/`

Scoring screen for one round: active candidates (finals rounds: announced finalists
only), existing scores prefilled, min/max range enforced. Redirects to `/score/home/`
with a warning when the round is locked, the judge is not assigned, or finals scoring
is not open yet.

#### `POST /score/submit/`

Idempotent upsert of one judge input for one candidate in one round. The submitting
judge is always the authenticated account (session cookie + `X-CSRFToken`); a
`judge_email` field is ignored. Non-POST returns `405`.

Request body (JSON or form-encoded):
```json
{"round": 1, "candidate": 5, "value": 8.5}
```

Responses:
- `200`: `{"ok": true, "created": bool, "leaderboard": [...]}` — fresh leaderboard included
- `400`: `missing field`, `invalid request body`, `invalid score value`,
  `out of range (min–max)`, `round is locked`, or no linked judge identity
- `403`: `not assigned to this round`; `candidate is not a finalist; finals scoring is
  restricted to the announced cast`
- `404`: unknown round/candidate **or malformed non-integer ids**
- `405`: non-POST method

Actual value changes stamp `edited_at`/`edited_by`. Every accepted write triggers a
debounced (~200 ms) WebSocket fan-out; the response carries the synchronous board.

### User settings

**GET/POST** `/settings/`

Form-dispatched by fields present:
- **Preferences** (`theme`, `text_size`): any slug from the 18-theme `User.THEME_CHOICES`
  (9 light/dark families; default `guild`), `text_size` = `normal` | `large`. Atomic:
  one invalid field saves nothing and flashes an error.
- **Quick light/dark toggle** (`toggle_mode`, optional `next`): flips the current theme
  to its family partner (e.g. Guild ↔ Midnight); only same-site relative `next` paths
  are honored.
- **Password change** (`current_password`, `new_password1`, `new_password2`) — staff
  only; judge passwords are admin-managed and rejected here. Verifies the current
  password via `authenticate` and the new one via Django's `validate_password`.

Preferences are stored on the `User` row and rendered as `body` theme/text-size classes.

### Live board & results

Gating rule (`_standings_open_to`): staff always; anonymous viewers only when
`Brand.board_public` is on; authenticated judges never (redirect to `/score/home/`;
WebSocket close code `4403`).

#### `GET /board/`

Live rankings table (rank, number, candidate, per-round averages, total). `?mode=final`
shows the Stage 2 finalists board when two-stage mode is on (otherwise falls back to
the single board). Zero-round events render "No rounds configured."

#### `GET /board/data/`

JSON `{"leaderboard": [...], "mode": "prelim" | "final"}` — the freshness fallback
polled by the board; `403 {"error": "not authorized"}` when gated.

#### `GET /results/`

Printable winners sheet: top-3 podium + full ranked table, event header, print CSS.
Switches to the finalists sheet once a cast exists; zero-round/empty shows
"No scores recorded yet; nothing to announce."

#### `POST /board/advance-finalists/`

Staff only, POST only; two-stage mode with no Stage 2 score yet. Atomically computes
the Stage 1 top `Brand.finalist_count`, clears the previous cast and flags the new
finalists. Falls back to `/board/`.

### WebSocket

`ws://<server>:2105/ws/board/` — `BoardConsumer` joins the `board` group. Staff always,
anonymous only when `board_public`; judges rejected (close code `4403`). Incoming
frames are ignored (no client-to-server triggers). Broadcasts are debounced in
`tabapp/broadcast.py`; failures are logged and counted in `health()` (dashboard banner).

---

## Admin endpoints (`/manage/`, staff only)

Non-staff users are flashed "Staff only." and redirected to `/board/`.

| Route | Methods | Purpose |
|-------|---------|---------|
| `/manage/dashboard/` | GET | Stats, broadcast-health banner |
| `/manage/judges/` | GET/POST | Judge + login-account CRUD (role Judge/Admin, username, password, self-lockout guards); account + Judge row saved in one transaction |
| `/manage/rounds/` | GET/POST | Round CRUD: name, description, min/max, order, stage, assigned judges |
| `/manage/candidates/` | GET/POST | Candidate CRUD: name, unique number, active flag, portrait upload (PIL-validated, ≤8 MB) |
| `/manage/settings/` | GET/POST | Event identity, palette, two-stage knobs, theme manager, background upload, CSV export + reset controls |
| `/manage/progress/` | GET | Judge coverage matrix (scored / active candidates per judge×round) |
| `/manage/activity/` | GET | Recent score audit feed (up to 100 rows) |
| `/manage/judges/<int:judge_id>/reset-password/` | POST | Staff reset of a judge's password (typed or generated once in flash) |
| `/manage/judges/delete/<int:judge_id>/` | DELETE | Delete judge + linked login; `405` + `Allow: DELETE` otherwise |
| `/manage/candidates/delete/<int:candidate_id>/` | DELETE | Delete candidate (+ portrait); `405` + `Allow: DELETE` otherwise |
| `/manage/rounds/delete/<int:round_id>/` | DELETE | Delete round (cascades scores); `405` + `Allow: DELETE` otherwise |
| `/manage/background/upload/` | POST | JSON multipart upload of `background` image (PIL-validated, ≤8 MB); `{"ok": true, "url": ...}` or `400 {"error": ...}` |
| `/round/<int:round_id>/finalize/` | POST | `action=lock|unlock`; GET → `405`; unknown/missing action changes nothing |
| `/export/` | GET | CSV download of all scores: `Candidate,Number,Round,Judge,Score,Created,Edited` |
| `/reset/scores/` | POST (GET is a no-op redirect) | Delete all scores + clear finalist cast + broadcast zeroed board; redirect to `/manage/dashboard/` |

Malformed non-integer ids supplied in POST/JSON payloads return `404` (never `500`).

Event Settings validation notes:
- Event identity save (`pageant_name`, `slogan`, `board_public`, `two_stage_enabled`,
  `finalist_count` 1–50, `carryover_percent` 0–100) is atomic: an invalid number shows
  an error and saves nothing.
- Theme manager actions (`theme_action=create|update|apply|delete`) validate six hex
  swatches; Apply copies the palette onto `Brand.palette` (no FK).
- Image uploads (candidate photo, logo, background) must be real images (PIL `verify()`)
  and ≤8 MB.

---

## Error format

JSON endpoints return `{"error": "<message>"}` on failure. HTML views use Django
messages + redirects. Status code summary: `200` success, `302` redirect/PRG,
`400` bad input, `403` forbidden/role gate, `404` missing or malformed id,
`405` wrong HTTP method.
