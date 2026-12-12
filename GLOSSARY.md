# Tabulation App

Real-time pageant scoring for a single event on a LAN: judges enter scores, and board screens reflect them live. This glossary covers the live-board delivery vocabulary settled during the broadcast-reliability design pass (2026-12-11).

## Language

### Live board delivery

**Broadcast**:
The pushed delivery of a fresh leaderboard to every connected board screen after scores or competition state change (score edits, the announced cast, a full reset). Rapid score submissions coalesce into one broadcast after a brief quiet window, not one per submission. Delivery is best-effort; reporting a failure is not.
_Avoid_: push, fan-out, WS update

**Snapshot**:
An on-demand delivery of the full leaderboard — page load, board connect, or periodic polling — as opposed to a pushed broadcast.
_Avoid_: poll result, refresh

**Broadcast Health**:
Whether recent broadcasts have succeeded. A failing broadcast is always reported to staff; it is never absorbed silently and never blocks a score from being saved.
_Avoid_: silent drop, dead board
