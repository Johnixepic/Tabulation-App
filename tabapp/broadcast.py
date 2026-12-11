"""Live-board broadcast: debounce, fan-out, and failure reporting (ticket #2).

Every score write recomputes the leaderboard and fans it out over WebSockets.
When many judges submit at once that is a thundering herd: N submissions ->
N full recomputes + broadcasts. Debouncing batches rapid writes into ONE
broadcast `BROADCAST_DEBOUNCE_SECONDS` after the last one, so the board
refreshes with the final state and nothing is dropped. The submitting judge
still gets the fresh leaderboard in their HTTP response immediately.

Delivery contract: best-effort delivery, mandatory reporting. A broadcast
that fails never blocks or loses a score — scores are saved before the
broadcast is scheduled — but it is never silent either: every failure is
logged at ERROR with exception detail and counted in `health()`, which the
admin dashboard banner surfaces to staff.

Healing model (accepted, no retry queue): the board recovers on its own via
the next score write, a WebSocket reconnect snapshot, or the finals board's
polling. Retries were rejected as extra state for a LAN app whose clients
already recover; the stale window is bounded by event activity.

The debounce timer lives in this process's memory: a restart loses pending
broadcasts, which the healing model above covers.
"""
import logging
import threading

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.utils import timezone

logger = logging.getLogger(__name__)

CHANNEL_GROUP = "board"
BROADCAST_DEBOUNCE_SECONDS = 0.2

# One lock guards the debounce timer and the health counters; acquisition is
# never nested, so there is no deadlock path between schedule and send.
_lock = threading.Lock()
_timer = None

# In-process broadcast health; the dashboard banner reads it via health().
_consecutive_failures = 0
_last_failure_at = None


def broadcast_board(leaderboard):
    """Push a fresh leaderboard to every connected board client.

    Never raises: a channel-layer problem must not surface as a failed score
    submission. Failures are logged with exception detail and counted; the
    next success clears the counter (see `health`). Owns the failure policy,
    so any caller — the debounce timer or a direct one — gets the same
    never-silent contract.
    """
    global _consecutive_failures, _last_failure_at
    try:
        layer = get_channel_layer()
        if layer is None:
            raise RuntimeError("no channel layer configured")
        async_to_sync(layer.group_send)(
            CHANNEL_GROUP,
            {"type": "board.message", "leaderboard": leaderboard},
        )
    except Exception:
        with _lock:
            _consecutive_failures += 1
            _last_failure_at = timezone.now()
            failures = _consecutive_failures
        logger.exception("live board broadcast failed (%d consecutive)", failures)
        return
    with _lock:
        _consecutive_failures = 0
        _last_failure_at = None


def health():
    """Broadcast health snapshot for the admin dashboard banner.

    Returns {"failing": bool, "consecutive": int, "last_failure": datetime|None}.
    """
    with _lock:
        return {
            "failing": _consecutive_failures > 0,
            "consecutive": _consecutive_failures,
            "last_failure": _last_failure_at,
        }


def _flush_broadcast(leaderboard):
    """Send one debounced broadcast (runs on the timer thread).

    No try/except here on purpose: broadcast_board owns the failure policy,
    so a hiccup is reported there instead of being swallowed at this seam.
    """
    global _timer
    with _lock:
        _timer = None
    broadcast_board(leaderboard)


def schedule_broadcast(leaderboard, delay=None):
    """Schedule a broadcast, cancelling any still-pending one."""
    global _timer
    if delay is None:
        delay = BROADCAST_DEBOUNCE_SECONDS
    with _lock:
        if _timer is not None:
            _timer.cancel()
        timer = threading.Timer(delay, _flush_broadcast, args=(leaderboard,))
        _timer = timer
        timer.start()