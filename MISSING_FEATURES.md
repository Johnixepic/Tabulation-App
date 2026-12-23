# Missing Features & Gaps: Implementation Spec

> **Status (2026-12-23):** All items below are **Done** except P0-3 (real-hardware LAN
> test remains an operational checklist, not code). This file is kept as the historical
> spec + current verification checklist. See `AGENTS.md` for the authoritative current
> state of the app.

## Priority: Before pageant day (P0)

---

### P0-1: Per-round judge assignment — **Done**

`Round.judges` (ManyToMany to `Judge`, blank = all judges) exists. Enforced in
`score_submit` (`403 {"error": "not assigned to this round"}`) and surfaced earlier:
unassigned rounds show **Not assigned** on `/score/home/` with no scoring link, and
`/score/round/<id>/` redirects back with a warning before a judge can fill a sheet.
Staff-linked Judge rows are excluded from assignment pickers and the progress matrix.
Tests: `test_access_and_descriptions.py`, `test_views_score.py`, `test_multiple_admins.py`.

---

### P0-2: Production hardening (SECRET_KEY + DEBUG) — **Done**

`config/settings.py` reads `.env` (python-dotenv), generates a random key via
`setup.sh`/`setup.bat`/frozen bootstrap when missing, and honours `DJANGO_DEBUG=0`.
`.env` is gitignored. Before a real event confirm the live `.env` has `DJANGO_DEBUG=0`
and a real `DJANGO_SECRET_KEY` (the dev machine currently has `DEBUG=1`).

---

### P0-3: LAN integration test with real hardware — **Pending operational check**

The only open item. Run on the actual event machine and one phone/tablet:

1. Start the server: `./TabulationApp.sh` (Linux) or `TabulationApp.bat` (Windows) —
   daphne serves **port 2105**.
2. From a tablet on the same LAN, open `http://<server-ip>:2105/login/`.
3. Log in as a judge account → verify `/score/home/` renders.
4. Submit scores for one round → verify success and prefill persists on reload.
5. Open `http://<server-ip>:2105/board/` from a second device (staff or
   `board_public=True`) → verify the leaderboard shows submitted scores.
6. Verify live WebSocket updates when a judge submits.
7. Lock the round → judge sees the locked redirect and API returns `400`.
8. Unlock the round → judge can score again.
9. Test Chrome/Edge (Windows tablet) and Safari/Chrome (iPad).

**Expected failures to watch for:**
- WebSocket blocked behind a corporate proxy/firewall (rare on LAN)
- SQLite WAL unsupported by ancient sqlite3 (< 3.7.x) — check with
  `python -c "import sqlite3; print(sqlite3.sqlite_version)"`
- Static files missing if `collectstatic --noinput` was not run
- Windows firewall closed: run `TabulationApp.bat status` / `firewall.ps1` (UAC prompt)

---

## Priority: Before or during event (P1)

---

### P1-1: Data export / backup — **Done**

- `GET /export/` (staff) streams every score as CSV:
  `Candidate,Number,Round,Judge,Score,Created,Edited`.
- Event Settings has an **Export Scores (CSV)** button.
- Offline backup procedure: copy `db.sqlite3` while the server is stopped:
  `cp db.sqlite3 db.sqlite3.bak.$(date +%Y%m%d)` (Windows: `copy db.sqlite3 ...`).
- `archive_event` management command writes JSON + CSV snapshots.
- Tests: `test_views_admin.py::ExportResetTests`, `test_commands.py`, `test_archive.py`.

---

### P1-2: Reset all scores action — **Done**

- `POST /reset/scores/` (staff) deletes all scores, clears `is_finalist`, and broadcasts
  the zeroed board. GET is a no-op redirect. A confirm dialog guards the Event Settings
  button (`Event Settings → Data → Reset All Scores`).
- CLI: `python manage.py reset_scores --yes` (same semantics).
- Tests: `test_views_admin.py::ExportResetTests`, `test_two_stage.py::ResetClearsCastTests`,
  `test_commands.py`.

---

### P1-3: MCP server dependency note — **Done**

Documented in `README.md` / `AGENTS.md`: `pip install fastmcp` then
`python -m mcp_server.run`. Optional; not required for the event.
