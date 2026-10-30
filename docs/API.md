# Tabulation App — API Documentation

## Overview

The Tabulation App consists of two backend services:

1. **Rust Actix-web Backend** (Port 2260) — Authentication and core data API
2. **Python Django Backend** — Web interface, scoring, and admin functions

---

## Rust Backend API (Actix-web)

Base URL: `http://<server>:2260`

### Health Check

**GET** `/health`

Returns database connectivity status.

**Response:**
- `200 OK` — Body: `"Database connected successfully"`
- `500 Internal Server Error` — Body: `"DB error: <message>"`

### Login

**POST** `/api/login`

Authenticate as admin. Uses hardcoded credentials.

**Request Body (JSON):**
```json
{
  "username": "sencil.johnaris@cec.edu.ph",
  "password": "SENCIL202410137"
}
```

**Responses:**
- `200 OK` — `{"status":"success","message":"Login successful"}`
- `400 Bad Request` — `"Username and password are required"`
- `401 Unauthorized` — `{"status":"error","message":"Invalid credentials"}`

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

Submit a score for a candidate in a round. Idempotent — duplicate submissions (same judge/candidate/round) are rejected.

**Request Body (JSON):**
```json
{
  "round_id": 1,
  "candidate_id": 5,
  "judge_id": 3,
  "value": 8.5
}
```

**Responses:**
- `200 OK` — Score accepted
- `400 Bad Request` — Invalid data or round finalized

#### Round Scoring Screen

**GET** `/score/round/<round_id>/`

Render the scoring interface for a specific round.

#### Score Home

**GET** `/score/home/`

Judge landing page — select a round to score.

#### Live Board

**GET** `/board/`

Admin/judge view of live rankings. Shows candidates ranked by grand total.

#### Finalize Round

**POST** `/round/<round_id>/finalize/`

Lock a round so no more scores can be submitted.

**Response:**
- `200 OK` — Round finalized
- `400 Bad Request` — Already finalized

---

## WebSocket / Real-time Updates

The app uses Django's consumer infrastructure (`consumers.py`) for live leaderboard updates. Judges' score submissions trigger real-time rank recomputation and broadcast to the live board.

---

## Error Handling

| Status Code | Meaning |
|-------------|---------|
| 200 | Success |
| 400 | Bad request (invalid data, round finalized) |
| 401 | Unauthorized (invalid credentials or not logged in) |
| 403 | Forbidden (insufficient permissions) |
| 500 | Internal server error |
