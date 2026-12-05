# Codebase Review — Full Audit

## Bugs found & fixed this session

| # | File | Issue | Fix applied |
|---|------|-------|-------------|
| 1 | `tabapp/templates/score_home.html` | Empty `{% for c in request.user.candidate_scores.all %}{% endfor %}` — leftover debug | Removed |
| 2 | `tabapp/views.py` | `finalize_round` had no permission check — any logged-in user could lock/unlock rounds | Added `is_staff` guard + error message |
| 3 | `tabapp/consumers.py` | WebSocket accepted unauthenticated connections — anyone on LAN could subscribe to live scores | Added `if not self.scope["user"].is_authenticated: await self.close()` |
| 4 | `tabapp/views.py` | `score_submit` set `edited_by=request.user` even when judge resolved by email (anonymous user) | Only sets `edited_by` when `request.user.is_authenticated` |
| 5 | `tabapp/views.py` | Unused imports: `authenticate`, `messages` (as bare name), `Brand`, `Avg` | Removed |
| 6 | `tabapp/templatetags/tabapp_tags.py` | `safejson` returned a plain `str`, so autoescape turned every JSON `"` into `&#34;` inside `<script>` — a JS syntax error that killed all Rounds-page handlers (edit/lock/delete/add did nothing) | Filter now returns `mark_safe` output with `<`, `>`, `&` escaped as `\uXXXX` (valid JSON, neutralizes `</script>` breakout); regression tests in `SafeJsonInlineScriptTests` |
| 7 | `tabapp/templates/final_results.html` | Multi-line `{# #}` comment rendered **verbatim** at the top of every /results/ page — Django's inline-comment regex has no `re.DOTALL`, so it only matches single-line comments | Comment collapsed to one line; regression tests: live-page check + `TemplateCommentHygieneTests` scans every template for unbalanced `{#`/`#}` per line |
| 8 | `tabapp/views.py::admin_judges` + `admin_judges.html` | The Judges form had a Password field but **no username field** — the login name was silently forced to the email, so admins couldn't see or set it, and editing a judge's email silently renamed their account (breaking their login) | Form now has an explicit "Login Username" field (blank → falls back to email; edit prefills the current one); new judges without a password are rejected up front (an account with no password can never log in); duplicate-username check covers the explicit name; 5 regression tests in `AdminJudgesTests` |
| 9 | `style.css` mobile media query + all table templates | On phones (≤768px) the sidebar shrank to a 60px rail with `.sidebar-link span { display:none }` — which hid **both** label and emoji spans, leaving an empty strip; wide tables (board, progress matrix) were crushed unreadable; `user-scalable=no` blocked pinch-zoom | Sidebar is now a fixed bottom bar ≤900px (icon-over-label, horizontally scrollable, safe-area insets); every `<table>` wrapped in `.table-wrap { overflow-x:auto }`; viewport meta allows zoom; modals capped at 86vh; regression tests in `ResponsiveLayoutTests` |

## Architecture review — what's working well

- **Scoring engine** (`services.py`): correct, deterministic, idempotent. Tie-break by candidate number is solid.
- **Idempotency**: `unique_together` on Score + `update_or_create` pattern works correctly.
- **Lock/unlock**: round lock blocks both UI (redirect) and API (400). Admin-only after fix.
- **Theming**: CSS variables from Brand.palette live-recolor all screens. Zero CDN dependency.
- **WebSocket board**: reconnects with exponential backoff, keeps tablet awake via Wake Lock API.
- **Auth model**: hybrid admin/judge roles. Staff-only board unless `board_public` is set.
- **Audit trail**: `edited_at`/`edited_by` on Score captures modifications.
- **Static files**: self-contained CSS + JS, no external dependencies.

## Remaining gaps / TODOs (non-blocking but recommended)

### 1. No per-round judge assignment (spec gap)
Original ticket #03 mentioned "per-round judge pools" but the current model has no mechanism to restrict which judges score which rounds. Any authenticated judge can score any open round. This is a simplification — acceptable if all judges score all rounds, but if you need selective assignment, add a `Round.judges` ManyToManyField or a separate `JudgeRoundAssignment` model.

### 2. GrandTotalLog is dead code
The `GrandTotalLog` model exists in `models.py` but no code writes to it. The leaderboard is computed on demand (read from Score log each time). If you want historical snapshots, wire up writes in `score_submit`; otherwise delete the model to avoid confusion.

### 3. No data export / backup
No way to export scores or back up the database. For a pageant app this is important — if the SQLite file corrupts, all scores are lost. Recommend:
- Add a `/admin/export/` view that dumps scores as CSV/JSON
- Document regular `cp db.sqlite3 db.sqlite3.bak` as part of the run procedure

### 4. No "reset all scores" button
If scoring goes wrong mid-event, there's no easy way to clear all scores and start over (short of deleting via Django admin). Consider adding an admin action "Clear all scores" on the Score model.

### 5. MCP server requires `fastmcp`
The MCP branding server (`mcp_server/`) depends on the `fastmcp` package which is not installed in the default Python environment. The Windows server needs:
```
pip install fastmcp
```
Document this explicitly in README.

### 6. No Django test suite
Only a manual e2e script exists (`/tmp/final_e2e.py`). Before pageant day, add at least:
```bash
python manage.py test tabapp --keepdb
```
with tests covering: scoring, locking, idempotency, permission checks, leaderboard math.

### 7. board.js empty state
When no scores exist yet, the WebSocket sends an empty array and the table shows blank rows. Consider rendering a "No scores yet" placeholder instead.

### 8. WebSocket broadcast on every submit (performance)
Every score write triggers a full `compute_leaderboard()` + broadcast to all connected clients. For a small LAN this is fine, but if many judges score simultaneously you could add debouncing (batch broadcasts 200ms after last write). Low priority for current scale.

### 9. DEBUG=1 by default
`DJANGO_DEBUG` defaults to `"1"` in settings.py. Turn this off on the production server:
```bash
export DJANGO_DEBUG=0
```

### 10. SECRET_KEY placeholder
The default `DJANGO_SECRET_KEY` is a known string. Generate a real one on the server:
```python
from django.core.management.utils import get_random_secret_key
print(get_random_secret_key())
```
Then set `DJANGO_SECRET_KEY=<output>` in the server's `.env`.

---

## Verdict

The app is **functionally correct and ready for LAN deployment** after the fixes applied this session. The 5 bugs found and fixed were real runtime issues. The remaining gaps are either intentional simplifications (no per-round judge assignment) or nice-to-haves (export, test suite, empty-state UI). 

**Before pageant day, prioritize:**
1. Run the e2e script on the actual Windows server (not just this sandbox)
2. Generate a real `DJANGO_SECRET_KEY` and set `DJANGO_DEBUG=0`
3. Add at least one manual test pass with real judges on real tablets on the LAN
4. Decide whether per-round judge assignment is needed — if yes, implement before event day
