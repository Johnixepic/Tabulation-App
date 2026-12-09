# Ticket #18: Debounce WebSocket broadcasts

## Context
Every score write triggers a full `compute_leaderboard()` + broadcast to all
connected clients. When many judges score simultaneously, this causes thundering-
herd recomputation. A short debounce (200ms) batches rapid writes into one
broadcast.

## Acceptance criteria
- [ ] Multiple rapid score submissions within 200ms trigger only one broadcast
- [ ] Leaderboard is still updated within ~200ms of the last write (no perceptible delay)
- [ ] No stale or missing updates (debounce must not drop broadcasts)

## Implementation notes
In `tabapp/views.py`, replace the immediate `broadcast_board()` call in
`score_submit` with a debounced version:
```python
import time
_broadcast_timer = None

def _debounced_broadcast(leaderboard):
    global _broadcast_timer
    if _broadcast_timer:
        _broadcast_timer.cancel()
    def send():
        from tabapp.consumers import broadcast_board
        broadcast_board(leaderboard)
    _broadcast_timer = threading.Timer(0.2, send)
    _broadcast_timer.start()
```
Add `import threading` at the top of views.py.

**Caveat:** In-memory timer won't survive a process restart. Acceptable for
a single-event LAN app. If Django reloads (debug mode), the timer resets; fine.

## Files to touch
- `tabapp/views.py`
