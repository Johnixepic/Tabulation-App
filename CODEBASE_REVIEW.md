# Codebase Review: Full Audit

## Bugs found & fixed this session

| # | File | Issue | Fix applied |
|---|------|-------|-------------|
| 1 | `tabapp/templates/score_home.html` | Empty `{% for c in request.user.candidate_scores.all %}{% endfor %}`, leftover debug | Removed |
| 2 | `tabapp/views.py` | `finalize_round` had no permission check: any logged-in user could lock/unlock rounds | Added `is_staff` guard + error message |
| 3 | `tabapp/consumers.py` | WebSocket accepted unauthenticated connections: anyone on LAN could subscribe to live scores | Added `if not self.scope["user"].is_authenticated: await self.close()` |
| 4 | `tabapp/views.py` | `score_submit` set `edited_by=request.user` even when judge resolved by email (anonymous user) | Only sets `edited_by` when `request.user.is_authenticated` |
| 5 | `tabapp/views.py` | Unused imports: `authenticate`, `messages` (as bare name), `Brand`, `Avg` | Removed |
| 6 | `tabapp/templatetags/tabapp_tags.py` | `safejson` returned a plain `str`, so autoescape turned every JSON `"` into `&#34;` inside `<script>`: a JS syntax error that killed all Rounds-page handlers (edit/lock/delete/add did nothing) | Filter now returns `mark_safe` output with `<`, `>`, `&` escaped as `\uXXXX` (valid JSON, neutralizes `</script>` breakout); regression tests in `SafeJsonInlineScriptTests` |
| 7 | `tabapp/templates/final_results.html` | Multi-line `{# #}` comment rendered **verbatim** at the top of every /results/ page: Django's inline-comment regex has no `re.DOTALL`, so it only matches single-line comments | Comment collapsed to one line; regression tests: live-page check + `TemplateCommentHygieneTests` scans every template for unbalanced `{#`/`#}` per line |
| 8 | `tabapp/views.py::admin_judges` + `admin_judges.html` | The Judges form had a Password field but **no username field**: the login name was silently forced to the email, so admins couldn't see or set it, and editing a judge's email silently renamed their account (breaking their login) | Form now has an explicit "Login Username" field (blank → falls back to email; edit prefills the current one); new judges without a password are rejected up front (an account with no password can never log in); duplicate-username check covers the explicit name; 5 regression tests in `AdminJudgesTests` |
| 9 | `style.css` mobile media query + all table templates | On phones the old sidebar shrank to a 60px rail and hid labels; wide tables were crushed; `user-scalable=no` blocked pinch-zoom | Mobile chrome is now the Icon Rail + Dock (bottom dock + top strip burger opening the All pages sheet; desktop hover-expanding icon rail); every table sits in `.table-wrap { overflow-x:auto }`; viewport allows zoom; modals capped at 86vh; tested (`ResponsiveLayoutTests`, `test_page_chrome.py`) |

## Architecture review: what's working well

- **Scoring engine** (`services.py`): correct, deterministic, idempotent. Tie-break by candidate number is solid.
- **Idempotency**: `unique_together` on Score + `update_or_create` pattern works correctly.
- **Lock/unlock**: round lock blocks both UI (redirect) and API (400). Admin-only after fix.
- **Theming**: CSS variables from Brand.palette live-recolor all screens. Zero CDN dependency.
- **WebSocket board**: reconnects with exponential backoff, keeps tablet awake via Wake Lock API.
- **Auth model**: hybrid admin/judge roles. Staff-only board unless `board_public` is set.
- **Audit trail**: `edited_at`/`edited_by` on Score captures modifications.
- **Static files**: self-contained CSS + JS, no external dependencies.

## Remaining gaps / TODOs (status reconciled 2026-12-23)

All ten items originally listed here have since been resolved, except the operational
notes at the end:

1. **Per-round judge assignment — Done.** `Round.judges` M2M; enforced in `score_submit`
   and surfaced on `/score/home/` + `/score/round/` (unassigned judge warned/blocked).
2. **GrandTotalLog dead code — Done.** Model removed (migration 0015); unused
   `round_active()` helper also removed.
3. **No data export / backup — Done.** `GET /export/` CSV + Event Settings button +
   `archive_event` snapshot command.
4. **No reset-all-scores button — Done.** `POST /reset/scores/` (clears scores + cast,
   broadcasts zeroed board) with confirm dialog on Event Settings; CLI `reset_scores --yes`.
5. **MCP server requires `fastmcp` — Documented.** Optional; see README/AGENTS.md.
6. **No Django test suite — Done.** Full suite under `tabapp/tests/` (run
   `python manage.py test tabapp`).
7. **board.js empty state — Done.** Empty-state row rendered for no scores/finalists/
   rounds.
8. **WebSocket broadcast on every submit — Done.** Debounced (~200 ms) fan-out with
   failure health reporting (`tabapp/broadcast.py`), deterministic debounce tests.
9. **DEBUG=1 by default — Operational.** Dev machine `.env` currently has `DEBUG=1`;
   flip `DJANGO_DEBUG=0` on the event server before the event.
10. **SECRET_KEY placeholder — Done in installers.** `setup.sh`/`.bat` and frozen
    bootstrap generate a random key; confirm the event server's `.env` has a real one.

Operational follow-ups still open:
- Real-hardware LAN test (P0-3 in `MISSING_FEATURES.md`).
- ~~Offline network: force-push rewritten `master` + tags and delete stale
  v1.0.0–v1.2.0 Windows release assets~~ — **Done 2026-12-23** (master `944507e`
  pushed; all three old release zips deleted; tags re-pointed).

---

## Verdict

The app is **functionally complete and ready for LAN deployment**; the full automated
test suite is green. What remains before pageant day is operational: run the real
hardware checklist, confirm production `.env` settings, and optionally settle the
progress-matrix inactive-candidate question.
