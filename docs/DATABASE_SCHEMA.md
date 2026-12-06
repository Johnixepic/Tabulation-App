# Tabulation App — Database Schema

## Overview

The app uses two separate SQLite databases:

1. **`tabulation.db`** — Rust backend authentication database
2. **`db.sqlite3`** — Django backend main application database

---

## Rust Backend Database (`tabulation.db`)

### Tables

#### `users`

Admin authentication table.

| Column       | Type      | Constraints              | Description           |
|--------------|-----------|--------------------------|-----------------------|
| `id`         | INTEGER   | PRIMARY KEY, AUTOINCREMENT | User ID               |
| `email`      | TEXT      | NOT NULL, UNIQUE         | Admin email address   |
| `password_hash`| TEXT    | NOT NULL                 | Hashed password       |
| `created_at` | TEXT      | NOT NULL, DEFAULT NOW    | Account creation time |

**Migration:** `001_users.sql`

---

## Django Backend Database (`db.sqlite3`)

### Tables

#### `auth_user` (Django AbstractUser)

Django's built-in user table, extended with a `role` field.

| Column       | Type      | Constraints              | Description           |
|--------------|-----------|--------------------------|-----------------------|
| `id`         | INTEGER   | PRIMARY KEY, AUTOINCREMENT | User ID               |
| `username`   | TEXT      | UNIQUE                   | Username              |
| `password`   | TEXT      | NOT NULL                 | Hashed password       |
| `email`      | TEXT      | NOT NULL                 | Email address         |
| `role`       | TEXT      | DEFAULT 'judge'          | 'admin' or 'judge'    |

#### `brand`

Pageant branding configuration (singleton).

| Column       | Type      | Constraints              | Description           |
|--------------|-----------|--------------------------|-----------------------|
| `id`         | INTEGER   | PRIMARY KEY, AUTOINCREMENT | Brand ID              |
| `palette`    | JSON      | NOT NULL                 | Color palette (JSON)  |
| `pageant_name`| TEXT     | DEFAULT 'Pageant Tabulation' | Pageant name       |
| `slogan`     | TEXT      | Blankable                | Pageant slogan        |
| `logo`       | IMAGE     | Blankable, Nullable      | Logo file path        |
| `board_public`| BOOLEAN  | DEFAULT False            | Board visibility      |

#### `candidate`

Pageant candidates.

| Column       | Type      | Constraints              | Description           |
|--------------|-----------|--------------------------|-----------------------|
| `id`         | INTEGER   | PRIMARY KEY, AUTOINCREMENT | Candidate ID          |
| `number`     | INTEGER   | UNIQUE, NOT NULL         | Contest number        |
| `name`       | TEXT      | NOT NULL                 | Candidate name        |
| `email`      | TEXT      | Blankable                | Contact email         |
| `active`     | BOOLEAN   | DEFAULT True             | Active status         |

#### `round`

Scoring rounds.

| Column       | Type      | Constraints              | Description           |
|--------------|-----------|--------------------------|-----------------------|
| `id`         | INTEGER   | PRIMARY KEY, AUTOINCREMENT | Round ID              |
| `name`       | TEXT      | NOT NULL                 | Round name            |
| `max_score`  | INTEGER   | NOT NULL                 | Maximum score allowed |
| `min_score`  | INTEGER   | NOT NULL, DEFAULT 0      | Minimum (floor) score; 0 = off |
| `order`      | INTEGER   | NOT NULL                 | Display/order index   |
| `finalized`  | BOOLEAN   | DEFAULT False            | Lock status           |

#### `judge`

Judge identities.

| Column       | Type      | Constraints              | Description           |
|--------------|-----------|--------------------------|-----------------------|
| `id`         | INTEGER   | PRIMARY KEY, AUTOINCREMENT | Judge ID              |
| `name`       | TEXT      | NOT NULL                 | Judge name            |
| `email`      | TEXT      | UNIQUE, NOT NULL         | Judge email           |
| `user_id`    | INTEGER   | FOREIGN KEY (auth_user)  | Linked Django user    |

#### `score`

Individual score submissions.

| Column       | Type      | Constraints              | Description           |
|--------------|-----------|--------------------------|-----------------------|
| `id`         | INTEGER   | PRIMARY KEY, AUTOINCREMENT | Score ID              |
| `round_field`| INTEGER   | FOREIGN KEY (round)      | Associated round      |
| `candidate`  | INTEGER   | FOREIGN KEY (candidate)  | Scoring candidate     |
| `judge`      | INTEGER   | FOREIGN KEY (judge)      | Submitting judge      |
| `value`      | DECIMAL   | NOT NULL                 | Score value           |
| `created_at` | DATETIME  | DEFAULT NOW              | Submission time       |
| `edited_at`  | DATETIME  | Blankable                | Last edit time        |
| `edited_by`  | INTEGER   | FOREIGN KEY (auth_user)  | User who edited       |

**Unique Constraint:** `(round_field, candidate, judge)` — ensures idempotent writes.

#### `grandtotallog`

Cached leaderboard snapshots.

| Column       | Type      | Constraints              | Description           |
|--------------|-----------|--------------------------|-----------------------|
| `id`         | INTEGER   | PRIMARY KEY, AUTOINCREMENT | Log ID                |
| `computed_at`| DATETIME  | UNIQUE, DEFAULT NOW      | Computation timestamp |
| `data`       | JSON      | NOT NULL                 | Leaderboard data      |

---

## Entity Relationship Diagram

```
┌──────────────┐     ┌──────────────┐     ┌──────────────┐
│   brand      │     │   round      │     │   score      │
├──────────────┤     ├──────────────┤     ├──────────────┤
│ id (PK)      │     │ id (PK)      │     │ id (PK)      │
│ palette      │     │ name         │     │ value        │
│ pageant_name │     │ max_score    │     │ round_field  │
│ slogan       │     │ order        │     │ candidate    │
│ logo         │     │ finalized    │     │ judge        │
│ board_public │     └──────┬───────┘     │ created_at   │
└──────────────┘            │             └──────┬───────┘
                            │                    │
                            ▼                    ▼
┌──────────────┐     ┌──────────────┐     ┌──────────────┐
│  candidate   │     │    judge     │     │grandtotallog │
├──────────────┤     ├──────────────┤     ├──────────────┤
│ id (PK)      │     │ id (PK)      │     │ computed_at  │
│ number       │     │ name         │     │ data         │
│ name         │     │ email        │     └──────────────┘
│ active       │     │ user_id (FK) │
└──────────────┘     └──────────────┘
                            │
                            ▼
┌──────────────┐
│   auth_user  │
├──────────────┤
│ id (PK)      │
│ username     │
│ role         │
└──────────────┘
```

## Indexes

- `candidate.number` — UNIQUE
- `judge.email` — UNIQUE
- `score.round_field, score.candidate, score.judge` — UNIQUE (composite)
- `grandtotallog.computed_at` — UNIQUE
