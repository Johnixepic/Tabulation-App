# Tabulation App — Wayfinding Map

## Destination

A local, LAN-hosted Django application that replaces the `Miss Totolan.xlsx` pageant tabulation workflow: judges on the same network score candidates across five rounds in real time, and a live leaderboard ranks them instantly. No internet required.

## Notes

- **Tracker**: local markdown (no git remote). One effort = one directory; map here, tickets under `issues/`.
- **Domain model** (from decoding `Miss Totolan.xlsx`):
  - Five rounds with configurable max score: Talent=10, Production=10, Interview=30, Swimsuit=25, Gown=25 (grand max = 100).
  - A *score* = mean of valid judge inputs per candidate per round.
  - *Grand total* = sum of the five round averages. *Rank* = descending by grand total.
- **Environment**: Python 3.11 available; Django NOT yet installed (provisioning is a build-prep task, not a decision).
- Observed scale: ~8 candidates, ~13–14 judges per round. Small, may grow.

## Decisions so far

<!-- one line per closed ticket: gist + link -->

- [live-scoring-architecture](../issues/05-live-scoring-architecture.md): **WebSocket/Django Channels recommended** (bidirectional, channel-layer broadcasts once to all LAN viewers; ~13-14 judges trivial). Judge-write path stays plain idempotent HTTP. SQLite: enable WAL + busy_timeout; never store the .sqlite3 file over NFS/SMB. Findings: [research/live-scoring-architecture.md](../research/live-scoring-architecture.md)

- [single-vs-multi-event](../issues/01-single-vs-multi-event.md): **Single-event.** One active pageant; when finalized it's archived (not reopened). No `Event` multi-tenant model needed — candidates/rounds are top-level. 

- [judge-auth-model](../issues/02-judge-auth-model.md): **Hybrid.** Roles: `admin` (you, full control) + `judge` (guest access). Every judge is a **unique, named identity** so scores are attributable for auditing. Resolves to per-judge login accounts, not anonymous score links. 

- [import-from-excel](../issues/03-import-from-excel.md): **Start empty** + full admin configuration. Track all fields (candidate number/name/email; judge identity). Rounds are configurable (name + max score); judges are assignable to specific rounds, so each of the 5 rounds can have its own judge pool and count. 

- [live-results-and-locking](../issues/04-live-results-and-locking.md): **Staff-only board** (admin only). **Admin lock/unlock**, reopen allowed for tie-breaks. Judge scores are **free to edit**; a **confirmation step before submit** ("Review & Submit"); edits *after* submit are allowed but **logged with who changed it and when** (audit trail via judge identity).

## Not yet specified

- How many candidates/judges at peak (affects DB choice & performance); currently small.
- Tie-breaking rules when two candidates share a grand total.
- Whether scores can be edited or voided after submission, and by whom.
- History of past pageants / multiple concurrent events (see ticket 01).
- Permissions model: who can add candidates, view raw judge data, and lock final totals.

## Out of scope

- Anything internet/cloud-based (multi-region hosting, cloud rendering). LAN-local only.
- Candidate video/photo management, ticketing, or public voting beyond the leaderboard.
- Native mobile apps — a responsive web UI on mobile browsers covers judges.

## Frontier (post-locked decisions)

| # | Ticket | Priority | Description |
|---|--------|----------|-------------|
| 10 | `10-per-round-judge-assignment` | P0 | Add ManyToMany Judge→Round; guard score_submit |
| 11 | `11-production-hardening` | P0 | Real SECRET_KEY + DEBUG=0 on server |
| 12 | `12-lan-integration-test` | P0 | End-to-end test on real Windows server + tablets |
| 13 | `13-data-export` | P1 | CSV export view + backup procedure |
| 14 | `14-reset-scores-button` | P1 | Staff-only reset button on board page |
| 15 | `15-mcp-server-dependency` | P1 | Document fastmcp install + run in README |
| 16 | `16-django-test-suite` | P2 | Automated tests for scoring, locking, permissions |
| 17 | `17-empty-state-board-ui` | P2 | "No scores yet" placeholder on live board |
| 18 | `18-broadcast-debouncing` | P2 | Debounce WebSocket broadcasts 200ms after last write |
