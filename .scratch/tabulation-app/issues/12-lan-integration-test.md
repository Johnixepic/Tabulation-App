# Ticket #12: LAN integration test with real hardware

## Context
The core logic was verified in a Linux sandbox. Before pageant day, the app
must be tested end-to-end on the actual Windows server with real tablets on
the LAN to catch environment-specific issues (SQLite version, static files,
WebSocket across network).

## Acceptance criteria
- [ ] Server starts on Windows: `python manage.py runserver 0.0.0.0:2026`
- [ ] Judge logs in from a tablet browser → score_home renders correctly
- [ ] Judge submits scores for one round → success message, redirected to score_home
- [ ] Staff opens `/board/` on a second device → leaderboard shows submitted scores
- [ ] Board updates in real-time when a judge submits (WebSocket push confirmed)
- [ ] Admin locks a round → judge is redirected away; API returns 400
- [ ] Admin unlocks the round → judge can score again
- [ ] Tested on Chrome and Edge (Windows tablet) and Safari/Chrome (iPad)
- [ ] `collectstatic` run successfully: `python manage.py collectstatic --noinput`

## Checklist to run
1. `python manage.py collectstatic --noinput`
2. `python manage.py runserver 0.0.0.0:2026`
3. From tablet: open `http://<server-ip>:2026/login/`, log in as judge
4. Submit scores, verify success
5. From second device: open `http://<server-ip>:2026/board/`, verify live updates
6. Admin: lock a round, verify judge blocked
7. Admin: unlock, verify judge unblocked
8. Check SQLite version: `python -c "import sqlite3; print(sqlite3.sqlite_version)"`; it must be >= 3.7.0 for WAL

## Files to touch
- None (test procedure only)
