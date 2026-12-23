# Project Structure: Module Map

A detailed map of every module, what it does, and how it connects to the rest of the app.
For agents that need to understand or modify specific parts of the codebase.

---

## Layer Overview

```
┌─────────────────────────────────────────────────────────────┐
│                        Templates                            │
│  base.html → board.html / score_home.html / score_round.html│
│  login.html / (admin templates)                             │
├─────────────────────────────────────────────────────────────┤
│                         Views                             │
│  index → StaffOrJudgeLoginView → score_home → round_scores │
│  score_submit → board_view → finalize_round → brand_json   │
├─────────────────────────────────────────────────────────────┤
│                        Services                           │
│  compute_leaderboard(): pure function, no HTTP side-effects │
│  current_brand() / serialize_palette()                     │
├─────────────────────────────────────────────────────────────┤
│                        Models                             │
│  User → Brand → Candidate → Round → Judge → Score         │
├─────────────────────────────────────────────────────────────┤
│                    Consumers + Broadcast                   │
│  tabapp/broadcast.py → BoardConsumer (WebSocket)          │
├─────────────────────────────────────────────────────────────┤
│                     MCP Server                            │
│  branding_mcp.py: AI-facing tools for brand customization  │
└─────────────────────────────────────────────────────────────┘
```

---

## Module Details

### `tabapp/models.py`

**Responsibility:** All persistent data. Read this to understand the domain model.

| Model | Fields | Key Behavior |
|-------|--------|--------------|
| `User` | extends AbstractUser; `role` (admin/judge), `theme`, `text_size` | `is_admin()`, light/dark theme toggle helpers |
| `Brand` | palette (JSON), pageant_name, slogan, logo, background, board_public, two_stage_enabled, finalist_count, carryover_percent | Singleton (pk=1); palette drives CSS variables live |
| `ColorTheme` | name (unique), palette (JSON, six hex swatches) | Saved palettes; Apply copies onto `Brand.palette` |
| `Candidate` | number (unique), name, photo, active, is_finalist | Ordered by number; inactive candidates excluded from leaderboard |
| `Round` | name, description, max_score, min_score, order, stage, finalized, judges (M2M) | `finalized=True` locks scoring; ordered by `order` field |
| `Judge` | name, email (unique), user (OneToOne, optional) | Named identity; scores are attributable to this record |
| `Score` | judge (FK), candidate (FK), round_field (FK), value (Decimal), edited_at, edited_by | Unique constraint: `(round_field, candidate, judge)`; writes are idempotent |

---

### `tabapp/services.py`

**Responsibility:** Pure scoring logic. No HTTP, no ORM mutations.

```python
compute_leaderboard() -> list[dict]
    # Returns: [{candidate, number, name, rounds: [{round, avg, max}], grand_total, rank}, ...]
    # Sorted desc by grand_total; tie-break asc by number

_round_averages(candidate) -> dict[int, Decimal]
    # Internal: {round_id: mean_of_scores}, used by compute_leaderboard

current_brand() -> Brand
    # Returns Brand.objects.get(pk=1), creates default if missing

serialize_palette(palette) -> str
    # Converts palette JSON to a CSS variable string for template injection.
    # Poison-proof: non-dict input falls back to the default palette; entries
    # that could break out of a CSS declaration are skipped (warn once).
```

**Rule:** When modifying scoring logic, edit only this file. Views and templates consume the output; they do not compute rankings themselves.

---

### `tabapp/views.py`

**Responsibility:** HTTP request handling. Routes users, validates input, triggers broadcasts.

| View | Method | Key Logic |
|------|--------|-----------|
| `index` | GET | Authenticated admin → board; judge → score_home; anonymous → login |
| `StaffOrJudgeLoginView` | GET/POST | Custom login; routes by role after auth |
| `logout_view` | GET | Clears session, redirects to login |
| `brand_json` | GET | Public (no auth): returns palette + rounds for judge client JS |
| `score_home` | GET | Lists open rounds for the logged-in judge |
| `round_scores` | GET | Shows candidate scoring form for one round; prefills existing scores |
| `score_submit` | POST | Validates round not finalized; upserts Score; calls `schedule_broadcast()` (debounced fan-out in `tabapp/broadcast.py`) |
| `board_view` | GET | Renders live leaderboard template (staff-only unless board_public) |
| `finalize_round` | POST | Admin-only; toggles Round.finalized (no broadcast — the board heals on the next score write) |

**Key patterns:**
- All score writes go through `update_or_create` for idempotency.
- `schedule_broadcast()` runs after every successful score write (the only call site); failures are logged at ERROR and counted in `health()`, never silent — see `tabapp/broadcast.py`.
- `round_scores` and `score_submit` both check `rnd.finalized`; UI and API are consistent.

---

### `tabapp/consumers.py`

**Responsibility:** WebSocket server for the live board.

```python
class BoardConsumer(AsyncJsonWebsocketConsumer):
    connect()    # Auth guard → reject unauthenticated; join "board" group; send snapshot
    disconnect() # Leave group
    board_message() # Forward leaderboard event to client
```

**Fan-out** lives in `tabapp/broadcast.py` (next section); the consumer only gates and forwards.
No `receive_json` override: stray inbound frames are no-ops (Channels base class), never
recompute triggers — the board is push-only.

**Channel layer:** Uses Django's default `InMemoryChannelLayer` (fine for single-process LAN deployment). For multi-process later, swap to Redis.

---

### `tabapp/broadcast.py`

**Responsibility:** Debounced live-board fan-out + failure reporting (ticket #2).

```python
schedule_broadcast(leaderboard, delay=None) -> None
    # Cancel any pending timer, schedule one broadcast ~0.2s later (thundering-herd guard)

broadcast_board(leaderboard) -> None
    # Fan out to the "board" channel group; never raises — failures are logged at ERROR
    # with exception detail and counted in health()

health() -> {"failing": bool, "consecutive": int, "last_failure": datetime|None}
    # In-process broadcast health; surfaced as a banner on /manage/dashboard/
```

**Delivery contract:** best-effort delivery, mandatory reporting. No retry queue: the
board heals via the next score write, a WebSocket reconnect snapshot, or the finals
board's polling. The debounce timer is in-memory; a restart loses pending broadcasts,
which the healing model covers.

---

### `tabapp/urls.py` + `config/urls.py`

```
/admin/           → Django admin (staff-only)
/                 → index (redirect by role)
/login/           → StaffOrJudgeLoginView
/logout/          → logout_view
/brand/           → brand_json (public, no auth)
/board/           → board_view (authenticated)
/score/home/      → score_home (authenticated judge)
/score/round/<id>/→ round_scores (authenticated judge)
/score/submit/    → score_submit (POST, authenticated judge)
/round/<id>/finalize/ → finalize_round (POST, admin only)
```

---

### `tabapp/templates/`

| Template | Extends | Purpose |
|----------|---------|---------|
| `base.html` | - | Shell: brand bar, CSS vars, logout link |
| `board.html` | base.html | Live leaderboard table + WebSocket client |
| `login.html` | base.html | Login form with branded colors |
| `score_home.html` | base.html | Round selection for judges |
| `score_round.html` | base.html | Per-round scoring form (candidate rows, input fields) |

**CSS variables in templates:** `{{ css_vars }}` injected into `<style>` on every page. Edit `Brand.palette` → all screens update instantly.

---

### `tabapp/static/tabapp/js/board.js`

Self-contained WebSocket client. No dependencies.

- Connects to `ws://<host>/ws/board/` (prelim board; the finals board polls only)
- Always-on HTTP freshness poll (`/board/data/`) in **both** modes: prelims 10s as a
  backstop under the WS feed, finals 2.5s as their feed — self-heals silently dead sockets
- Honest status chip: green "live" on any successful render (WS or poll), amber
  "stale — retrying" after 3 consecutive failures, auto-recovers; transition-only console logs
- On close: exponential backoff reconnect (500ms → 1s → 2s → 5s max) + immediate snapshot refresh
- Uses Wake Lock API to keep tablets awake

---

### `mcp_server/`

Optional AI-facing module. Requires `pip install fastmcp`.

```python
# Tools exposed:
get_settings()           # Read current brand state
set_pageant(name, slogan) # Update pageant name and tagline
set_palette(**colors)    # Override individual palette colors
update_logo(file_path)   # Upload logo from local filesystem
```

Run with: `python -m mcp_server.run`
Security: full DB access, LAN only.

---

## Data Flow Diagram

```
Judge submits score (POST /score/submit/)
    │
    ├─► views.score_submit()
    │     ├─► get_object_or_404(Round, ...)
    │     ├─► if rnd.finalized: return 400
    │     ├─► Score.objects.update_or_create(
    │     │       round_field=rnd, candidate=cand, judge=judge,
    │     │       defaults={"value": score_value}
    │     │   )
    │     └─► schedule_broadcast(compute_leaderboard())  # tabapp/broadcast.py, ~200ms debounce
    │           ├─► services.compute_leaderboard()
    │           │     └─► Score.objects.filter(...).annotate(Avg("value"))
    │           └─► broadcast.broadcast_board()
    │                 └─► channel_layer.group_send("board", {...})
    │                       # failures: logged at ERROR + counted in health(); never silent
    │                       └─► BoardConsumer.board_message()
    │                             └─► send_json({"leaderboard": ...})
    │                                   └─► board.js renders table
```

---

## Extension Points

| Need | Where to change |
|------|-----------------|
| Add a round | Admin → Round model (no code change) |
| Change scoring formula | `tabapp/services.py::compute_leaderboard()` |
| Add a new role | `tabapp/models.py::User.ROLE_CHOICES` + `views.py` routing |
| Restrict judge-to-round | `tabapp/models.py::Round.judges` (M2M) + `views.py::score_submit` guard |
| Add data export | New view in `tabapp/views.py` + URL in `tabapp/urls.py` |
| Change UI colors | Admin → Brand palette (live, no restart) or MCP `set_palette()` |
| Add a new page | New view in `tabapp/views.py` + template in `tabapp/templates/` + URL |

---

## Conventions

1. **Never compute rankings in views or templates**: always use `compute_leaderboard()`.
2. **Always check `rnd.finalized` before accepting scores**; both UI and API must agree.
3. **Use `update_or_create` for score writes**: never raw `.create()` or `.save()` on Score.
4. **Call `schedule_broadcast()` (from `tabapp/broadcast.py`) after any state change that affects the leaderboard** — never send to the channel layer directly, and never swallow broadcast failures.
5. **Palette changes are live**: no restart needed; document this for staff.
6. **SQLite on NFS/SMB will fail**: the file must live on local disk.
7. **MCP server is optional**: document `fastmcp` dependency separately from core requirements.
