# Tabulation App: Database Schema

## Overview

Single SQLite database, **`db.sqlite3`** (gitignored), configured with WAL mode and
`busy_timeout=5000`. Django owns the schema through `tabapp/migrations/` (latest:
`0015_drop_grandtotallog`). There is no separate backend database; the earlier Rust
experiment was removed.

---

## Tables (`tabapp` app)

### `tabapp_user` (extends `AbstractUser`)

Django's auth user, extended with role and appearance preferences.

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| `id` | INTEGER | PK, AUTOINCREMENT | User ID |
| `username` | TEXT | UNIQUE | Login name |
| `password` | TEXT | NOT NULL | Password hash |
| `email` | TEXT | Blankable | Email address |
| `is_staff` | BOOLEAN | DEFAULT False | Staff gate (admins) |
| `is_superuser` | BOOLEAN | DEFAULT False | Root console admin |
| `role` | TEXT | DEFAULT `'judge'` | `admin` or `judge` |
| `theme` | TEXT | DEFAULT `'guild'` | Per-user theme slug (18 choices, 9 light/dark families) |
| `text_size` | TEXT | DEFAULT `'normal'` | `normal` or `large` |

### `tabapp_brand`

Singleton event branding/configuration (pk 1).

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| `id` | INTEGER | PK | Brand ID |
| `palette` | JSON | NOT NULL | Color palette object (default Guild palette) |
| `pageant_name` | TEXT | DEFAULT `'Pageant Tabulation'`, max 120 | Event name |
| `slogan` | TEXT | Blankable, max 200 | Event slogan |
| `logo` | IMAGE | Blankable, nullable | Logo path (`brand/`) |
| `background` | IMAGE | Blankable, nullable | Full-bleed board background (`brand/bg/`) |
| `board_public` | BOOLEAN | DEFAULT False | Anonymous big-screen access to board/results |
| `two_stage_enabled` | BOOLEAN | DEFAULT False | Opt-in Stage 1/Stage 2 competition |
| `finalist_count` | POSITIVE INT | DEFAULT 3 | Number of Stage 1 finalists advancing |
| `carryover_percent` | POSITIVE INT | DEFAULT 0 | % of Stage 1 total carried into finals ranking |

### `tabapp_colortheme`

Saved brand palettes managed on Event Settings. Apply copies values onto
`Brand.palette` (no foreign key).

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| `id` | INTEGER | PK, AUTOINCREMENT | Theme ID |
| `name` | TEXT | UNIQUE, max 60 | Theme name |
| `palette` | JSON | NOT NULL | Six swatch keys: primary, accent, bg, surface, surface-2, text (hex colors) |

### `tabapp_candidate`

Pageant candidates.

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| `id` | INTEGER | PK, AUTOINCREMENT | Candidate ID |
| `number` | POSITIVE INT | UNIQUE, NOT NULL | Contestant number |
| `name` | TEXT | NOT NULL, max 150 | Candidate name |
| `photo` | IMAGE | Blankable, nullable | Optional portrait (`candidates/`) |
| `active` | BOOLEAN | DEFAULT True | Active status (inactive hidden from score entry/board) |
| `is_finalist` | BOOLEAN | DEFAULT False | Advanced to Stage 2 by Advance Finalists |

### `tabapp_round`

Scoring rounds.

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| `id` | INTEGER | PK, AUTOINCREMENT | Round ID |
| `name` | TEXT | NOT NULL, max 100 | Round name |
| `description` | TEXT | Blankable | Optional judge guidance |
| `max_score` | POSITIVE INT | DEFAULT 100 | Maximum score |
| `min_score` | POSITIVE INT | DEFAULT 0 | Input floor; 0 = off |
| `order` | POSITIVE INT | DEFAULT 0 | Display order |
| `stage` | INT | DEFAULT 1 | `1` = Preliminaries, `2` = Finals |
| `finalized` | BOOLEAN | DEFAULT False | Locked round (scores frozen) |
| `judges` | M2M → `tabapp_judge` | Blankable | Assigned judges; empty = all judges |

### `tabapp_judge`

Named judge identities, linked 1:1 to a login account.

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| `id` | INTEGER | PK, AUTOINCREMENT | Judge ID |
| `name` | TEXT | NOT NULL, max 150 | Judge name |
| `email` | TEXT | UNIQUE, NOT NULL | Email / audit identity |
| `user_id` | INT | FK → `tabapp_user`, SET_NULL, nullable | Linked login account (`judge_profile`) |

Staff-linked Judge rows are excluded from scoring-judge pickers and the progress matrix.

### `tabapp_score`

One judge's input for one candidate in one round.

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| `id` | INTEGER | PK, AUTOINCREMENT | Score ID |
| `round_field_id` | INT | FK → `tabapp_round`, CASCADE | Round |
| `candidate_id` | INT | FK → `tabapp_candidate`, CASCADE | Candidate |
| `judge_id` | INT | FK → `tabapp_judge`, CASCADE | Submitting judge |
| `value` | DECIMAL(8,3) | NOT NULL | Score value |
| `created_at` | DATETIME | DEFAULT now | Submission time |
| `edited_at` | DATETIME | Blankable, nullable | Last edit time |
| `edited_by_id` | INT | FK → `tabapp_user`, SET_NULL, nullable | User who last edited |

**Unique constraint:** `(round_field, candidate, judge)` — idempotent upserts.

---

## Entity relationships

```
Brand (singleton)          ColorTheme (standalone palettes)
Candidate 1───* Score *───1 Round *───* Judge 1───1 User (optional)
                  │                          
                  └──────── * Round        (Score cascades on candidate/round/judge delete)
```

## Indexes / uniqueness

- `candidate.number`: UNIQUE
- `judge.email`: UNIQUE
- `judge.user_id`: UNIQUE (OneToOne)
- `colortheme.name`: UNIQUE
- `score(round_field, candidate, judge)`: UNIQUE composite
- `user.username`: UNIQUE (Django auth)
