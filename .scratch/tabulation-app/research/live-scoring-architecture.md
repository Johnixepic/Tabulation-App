# Live Scoring Architecture (Ticket #05)

> Research findings for **issues/05-live-scoring-architecture.md**
> Context pointer back to ticket: `../issues/05-live-scoring-architecture.md` (relative to the `tabulation-app` repo root; use the exact issue URL in the tracker when linking from PRs / code comments).

## Scope
Design for **real-time live scoring** on a single LAN server that judges write to, with a **local SQLite backend**, delivered to a live leaderboard. Worked against the concrete operating constraints of this project:

- One central Django server on the LAN; judges score from their own devices/browsers over the network.
- **~13–14 concurrent judges** writing scores at any moment (plus however many viewers watch the leaderboard).
- **SQLite as the only database**: no Postgres/Redis unless we deliberately add infra later.
- Leaderboard must update in near-real-time when a judge submits/edits/corrects a score.

> Note on method: live web verification was unavailable for this pass, so specifics that are version-dependent (Django/Channels/SQLite versions) are stated with the assumption called out rather than asserted as current-version fact. Confirm against the pinned versions in `requirements.txt` / `pyproject.toml` before shipping. Official references are listed at the end.

---

## 1. Data model for live per-round averages + grand totals

### Guiding principle
**Keep writes append-only and cheap; materialize aggregates so reads never scan the score table.**

Do **not** compute a leaderboard average with an aggregation query on every refresh:

```sql
SELECT competitor_id, AVG(score) FROM scores WHERE round_id = ? GROUP BY competitor_id;
```

That re-scans every `Score` for the round on each poll, and every scan momentarily contends with judge writes on SQLite's write lock. Instead store the running totals and update them **inside the same transaction** that writes the score.

### Core entities (write-heavy / append-only)

| Model | Responsibility | Key notes |
|---|---|---|
| `Contest` | top-level event | one row per competition |
| `Round` | a scoring round (e.g. "Rhythm", "Short Program") | has `number`, `name`, `is_final`, ordering |
| `Competitor` | the subject being scored (skater/athlete/team) | name, federation, seed number |
| `Judge` / user | who submitted a score | tie-break on identity; panel can restrict which rounds a judge scores |
| `Score` | **one row per judge per competitor per round** (append-only write log) | the only table judges write to in steady state |

`Score` fields (suggested):

- `id`
- `round` (FK → `Round`)
- `competitor` (FK → `Competitor`)
- `judge` (FK → `Judge`/User)
- `value` (`DecimalField`, **never float**, for money/grade precision)
- `submitted_at` (auto now)
- `idempotency_key` (nullable unique), guarding against LAN retries / double-submit
- Unique constraint: `(round, competitor, judge)` → a judge may only ever hold one live score for a given competitor in a round. This is the primary double-score guard and makes re-submissions an *update*, not a second row.

### Materialized aggregate tables (the leaderboard's source of truth)

```
RoundScoreTotal(round_id, competitor_id)  -- per round standings
    count   Integer            # number of valid scores collected so far
    sum     DecimalField       # sum of valid scores (or -sum for "lower is better")
    avg     DecimalField       # precomputed, rounded with a single defined rule
    min / max  DecimalField    # optional display helpers
    updated_at Timestamp

GrandTotal(competitor_id)            # only after every required round is final
    count   Integer
    sum     DecimalField
    avg     DecimalField
    finalized Boolean
```

- `RoundScoreTotal` gives **O(1) / index-lookup** leaderboard reads, with no aggregation over `Score`.
- `GrandTotal` is derived only from **final** rounds. Two valid strategies (pick one):
  - **Lazy:** compute `GrandTotal` on read by summing `RoundScoreTotal` rows whose round `is_final` (cheap, small set; trivially correct). Good default.
  - **Eager:** maintain `GrandTotal` incrementally and flip `finalized=True` when the last required round closes. Slightly more write-time bookkeeping; avoids even a small read cost during finals.

### Indexes
- Unique `(round, competitor, judge)` on `Score`.
- `(round, competitor)` on `RoundScoreTotal` (the leaderboard lookup key).
- `competitor` on `GrandTotal`.

### The write transaction (atomic score + counter update)

The single most important rule: **a score edit/deletion and its counter update must be one atomic transaction**, so a crash mid-write can never desync the leaderboard from the score log.

```python
from django.db import transaction, models as m

def submit_score(round_id, competitor_id, judge_id, value, idempotency_key=None):
    with transaction.atomic() as tx:
        # 1) guard against double-submit / retry
        if idempotency_key:
            existing = Score.objects.filter(idempotency_key=idempotency_key).first()
            if existing is not None:
                return existing, "duplicate"

        # 2) upsert the score (one row per judge/competitor/round by unique constraint)
        score, _ = Score.objects.update_or_create(
            round_id=round_id, competitor_id=competitor_id, judge_id=judge_id,
            defaults={"value": value, "idempotency_key": idempotency_key},
        )

        # 3) update the running total with SET-based F() expressions.
        #    This is a single UPDATE statement -> atomic at the SQL level,
        #    so two writers can never lose each other's increment.
        total, _ = RoundScoreTotal.objects.update_or_create(
            round_id=round_id, competitor_id=competitor_id,
            defaults={},
        )
        RoundScoreTotal.objects.filter(pk=total.pk).update(
            count=m.F("count") + 1,
            sum=m.F("sum") + value,
        )

        # recompute avg with ONE rounding rule (e.g. ROUND(avg, 2)) here or on read
        new_avg = round((total.sum + value) / (total.count + 1), 2)
        RoundScoreTotal.objects.filter(pk=total.pk).update(avg=new_avg)

        # 4) if this competitor's required rounds are now all final, refresh GrandTotal
        if round_obj.is_final and competitors_all_rounds_final(competitor_id):
            _refresh_grand_total(competitor_id)

    return score, "ok"
```

Why `F()` updates instead of read-modify-write in Python:
- Read-modify-write (`total.count += 1; total.save()`) is a **race**: two concurrent increments can both read the same value and write the same result (lost update).
- A single `UPDATE ... SET count = count + 1` is one statement; SQLite serializes writes, so it is safe and correct without an explicit row lock.

### Tie-breaks (define deterministically)
A leaderboard must rank identically for every viewer. Define a stable tie-break order, e.g.:
1. `avg` (or `sum`, depending on scoring direction),
2. then by sum of best individual round(s),
3. then alphabetically by competitor name.

Compute ties in SQL with an explicit `ORDER BY` so there is exactly one correct ranking, not a per-client ordering drift.

### What NOT to do
- Don't store only the precomputed average and forget the count; you cannot recompute or detect missing scores without the count.
- Don't let the leaderboard endpoint touch `Score` directly; always read the denormalized tables.
- Don't run heavy queries on `Score` during a round; archive old rounds' `Score` rows out of the active set (e.g. move finalized rounds to an archive table / partition) to keep the write path fast and the DB file small.

---

## 2. Leaderboard delivery: WebSocket/Django Channels vs SSE vs long-polling

### Separate the two flows: they have different needs
| Flow | Needs | Recommended tech |
|---|---|---|
| **Judge writes** (submit / edit / correct a score) | reliability, idempotency, small payloads | Plain HTTP POST / REST. **No WebSocket needed.** |
| **Leaderboard delivery** (push updates to viewers) | low latency, one server → many viewers | WebSocket/Channels **or** SSE (see below). |

The judge count (~13–14) is a non-problem for the write side: 14 small JSON posts every few seconds is trivial WSGI/ASGI load. The only place real-time push matters is the leaderboard.

### Options compared

| Criterion | WebSocket (Django Channels) | Server-Sent Events (SSE) | Long-polling |
|---|---|---|---|
| Latency | Lowest (persistent socket) | Very low (streamed, one-way) | Highest (request/response round-trip each tick) |
| Bidirectionality | Full | Server→client only (leaderboard is one-way → fine) | Both, but chatty |
| Per-viewer cost | One persistent conn; cheap at 13–14 or thousands | One HTTP stream per viewer | One request every poll interval |
| Complexity | Highest (consumers, channel layer, reconnect logic) | Low (one streaming view + a broadcast hook) | Lowest code, worst UX |
| Proxy/Firewall friendly | Mostly; some infra hitches on raw WS | **Excellent** (ordinary HTTP, works behind any proxy) | Excellent |
| Reconnect behavior | Native frames + close codes; client handles | Browser auto-reconnects `EventSource` | Naturally resilient (just retries) |
| Burst of identical updates | Easy to coalesce per subscriber | Coalesce on the writer side (send once per change) | Wasteful: everyone re-fetches every interval |

### Recommendation (default for ~13–14 judges, one server)

**Primary default: Django Channels over WebSocket.**
- 13–14 judge connections is *tiny* for an ASGI server (Daphne/Uvicorn handle thousands of idle sockets). Scale is **not** the deciding factor here.
- Bidirectionality pays off beyond a single display screen: judges can receive their own live standings, round transitions, timer/hold events, and admin control signals without polling, all over one protocol.
- The **channel layer broadcasts a leaderboard change once** to every subscriber; viewers never re-fetch. This scales far better than SSE when there are many screens.
- On a single server run **one ASGI process**; use the default `InMemoryChannelLayer` (correct and simplest here). Reach for Redis only if you later run multiple workers, which (combined with SQLite's single-writer model) would also force write coordination. Don't add it now.

**Simpler alternative: Server-Sent Events.**
- Choose SSE if the leaderboard is essentially **one display (or a few viewers)** and you want minimal infra, easy debugging, and bulletproof proxy behavior.
- It is strictly simpler to operate than Channels and latency is more than adequate on a LAN. The one caveat: it's push-only, so if you later need judges to receive state/timer events over the same channel, that pushes you toward WebSocket.

**Avoid long-polling** as the default: it has the highest latency and most overhead of the three; only keep it if you need the absolute minimum code for a throwaway.

### Practical wiring notes (both options)
- **Broadcast on change, not on every keystroke.** Only push when `RoundScoreTotal` actually changed after a write; coalesce bursts so a judge's rapid edits produce one leaderboard frame. (Cheap and makes a huge difference to client CPU over a LAN.)
- **Keep DB access synchronous inside the worker.** Django's ORM is sync-only; Channels runs sync views/consumers in a threadpool, so do not try to async-await ORM calls. With 14 judges, a single process/threadpool handles everything.
- **SSE sketch** (pure Django, no Channels): a `StreamingHttpResponse` that reads the materialized totals and streams JSON frames on each score write; client uses native `EventSource`. Works behind any proxy.
- **Channels sketch**: a `LeaderboardConsumer` subscribes to a room channel (`contest_<id>`) and receives the serialized `RoundScoreTotal` payload pushed from the score-submit handler via `channel_layer.group_send`.

### Decision rule of thumb
- One/two viewers, display-only → **SSE** (simplest robust default).
- Many viewers, or judges need inbound state/timer/control → **WebSocket/Channels**.
- Never long-poll as the primary mechanism for live scoring.

---

## 3. SQLite concurrency gotchas and mitigations

SQLite on one server with ~14 writers is very doable **if** you respect its single-writer, file-locking model. The failures almost always come from ignoring those constraints.

| # | Gotcha | Mitigation (Django settings / code) |
|---|---|---|
| 1 | **Single writer; "database is locked" / `SQLITE_BUSY`.** One write blocks all readers/writers until it commits. | Keep transactions **short**. Set `busy_timeout` so writers *wait* instead of erroring. |
| 2 | **Default journal mode (`delete`) allows only one reader during a write, and the DB file can be actively deleted mid-write on some platforms → corruption risk.** | **`PRAGMA journal_mode=WAL`.** Readers keep reading an old snapshot while a writer writes; this is the single biggest concurrency win. (Persistent once set.) |
| 3 | **Long-running transaction / query holds the write lock**, starving everyone. | Avoid long reads during scoring; read from denormalized tables; don't run migrations/VACUUM mid-round. |
| 4 | **DDL / schema changes take an exclusive lock** → blocks everything. | Never run `migrate` while judges are live. Schedule schema changes between rounds / off-peak. |
| 5 | **`VACUUM` / `ANALYZE` take an exclusive lock.** | Run off-peak, or on a copied DB; keep the active file lean via round archiving instead. |
| 6 | **Foreign keys are NOT enforced at runtime** by default (Django doesn't set the pragma). | Set `PRAGMA foreign_keys=ON` per connection; enforce referential integrity in app logic/migrations. |
| 7 | **WAL `-wal`/`-shm` files grow / need to be writable.** | Lower `wal_autocheckpoint` (default 1000 pages) to bound file size; ensure the DB directory is writable and on a normal FS. |
| 8 | **Synchronous=FULL with default journal doubles write latency.** | With WAL, `PRAGMA synchronous=NORMAL` is safe on most platforms and ~2x faster for writes; use `FULL` only if tolerating zero data loss is mandatory. |
| 9 | **SQLite over a network filesystem (SMB/NFS) is explicitly unsupported**: lock semantics break, causing silent corruption / "unable to open database file". | **The `.sqlite3` file must live on the server's local disk.** Judges connect over LAN to the HTTP/WS server, never to a shared mount. This is the #1 deployment mistake for this topology. |
| 10 | **Multiple writer *processes* can't be serialized by SQLite alone** (it serializes connections within one process; cross-process needs coordination). | Run a single write-capable process/worker, or coordinate writers with an application-level lock (e.g. `filelock`) if multiple processes are required. |
| 11 | **Float precision lost in averages.** | Use `DecimalField` for scores/averages throughout; define one rounding rule for `avg`. |

### Recommended `DATABASES` config (single-process, single server)

```python
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": BASE_DIR / "db" / "live_scoring.sqlite3",   # on SERVER local disk
        "OPTIONS": {
            "busy_timeout": 5000,          # writers wait instead of throwing BUSY
            "read_only": False,
        },
        "CONN_MAX_AGE": None,              # ASGI: connections are per-thread anyway
        "CONN_MAX_IDLE": 30,               # Django 4.1+ : close idle conns to free fds
    }
}
```

And ensure WAL + foreign keys + NORMAL sync are applied on connect (via a `connection_created` signal or a migration), because the file-level PRAGMAs don't persist from a session unless written once:

```python
# in an AppConfig.ready() / connection signal
@receiver(connection_created)
def _sqlite_pragmas(conn, **kwargs):
    with conn.cursor() as c:
        c.execute("PRAGMA journal_mode=WAL;")
        c.execute("PRAGMA foreign_keys=ON;")
        c.execute("PRAGMA synchronous=NORMAL;")   # safe with WAL on most systems
        c.execute("PRAGMA wal_autocheckpoint=1000;")
```

### Deployment checklist for the LAN + single-server case
- [ ] SQLite file on the server's **local** disk (never a network share / NFS / SMB).
- [ ] Filesystem is not mounted `noatime`-hostile in a way that breaks mmap/locks (ext4/XFS fine; avoid exotic FS).
- [ ] Single ASGI process for both REST and Channels (so `InMemoryChannelLayer` works and the single-writer model is clean).
- [ ] WAL on, `busy_timeout` set, `synchronous=NORMAL`, `foreign_keys=ON`.
- [ ] No migrations / VACUUM mid-round.
- [ ] Leaderboard reads denormalized tables only; writes are short atomic transactions using `F()` updates.
- [ ] Broadcast leaderboard frames only on real change (coalesce bursts).

---

## Recommended architecture (summary)

```
Judges (13-14 browsers) ──HTTP POST──▶ Django REST (idempotent score submit)
                                            │  atomic txn: Score + RoundScoreTotal (F() update)
                                            ▼
                                     SQLite (WAL, single local file, single writer)
                                            │  group_send on change
                                            ▼
Django Channels ──WebSocket────▶ Leaderboard viewers (coalesced frames; tie-broken ranking)
```

- **Writes:** append-only `Score` + atomic `RoundScoreTotal`/`GrandTotal` updates via `F()` expressions, one transaction per submit.
- **Reads:** leaderboard served from denormalized totals: fast, no score-table scans, immune to write contention.
- **Delivery:** WebSocket/Channels by default (bidirectional, scales to many screens); SSE as the simpler single-display fallback; never long-polling.
- **SQLite:** WAL + `busy_timeout` + `synchronous=NORMAL` + `foreign_keys=ON`; file on local disk; single writer; no mid-round DDL/VACUUM.

## Open questions / verify before shipping
- Bake the exact scoring direction (higher vs lower is better) and the single, official `avg` rounding rule into one place.
- How a disqualified/corrected score is handled (edit vs void + resubmit) and whether it must stay within the same round's totals or retroactively adjust the grand total.
- Whether judges need inbound state (timer, round changes, their own standing) → if yes, WebSocket is required even for few viewers.
- Number of simultaneous leaderboard viewers (drives WS vs SSE) and whether displays are on the same LAN subnet (affects push latency expectations).
- Confirm pinned Django / Channels / SQLite versions and re-check the version-specific notes in this doc against current docs.

## Authoritative references (verify specifics against pinned versions)
- Django docs: SQLite backend, `OPTIONS` (`busy_timeout`, `read_only`), `CONN_MAX_AGE`/`CONN_MAX_IDLE`, transactions & `select_for_update` (note: no-op on SQLite).
- SQLite docs: "File Format And Corruption", WAL mode, locking and timeouts, PRAGMAs (`journal_mode`, `synchronous`, `busy_timeout`, `wal_autocheckpoint`, `foreign_keys`), network filesystem caveats.
- Django Channels docs: consumers, channel layers, `InMemoryChannelLayer` vs Redis, group broadcast.
- (Web verification was unavailable during this pass; links are by name rather than pasted to avoid stale/made-up URLs.)
