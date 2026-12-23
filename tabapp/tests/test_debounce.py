"""Broadcast debouncing (ticket #18).

Rapid judge submissions must collapse into ONE WebSocket fan-out, and the
broadcast that finally fires must carry the *latest* leaderboard (debounce
batches, it never drops state).

Deterministic: instead of sleeping past a real 200 ms timer thread, these
tests swap ``threading.Timer`` for a fake whose callbacks fire only when the
test asks. No sleeps, no timing flakiness under a loaded CI box.
"""
import json
from unittest import mock

from django.test import TestCase
from django.urls import reverse

from tabapp import broadcast as broadcast_module

from .helpers import make_candidate, make_judge, make_round, make_user


def post_json(client, url, payload):
    return client.post(url, data=json.dumps(payload), content_type="application/json")


def make_fake_timer():
    """Fake threading.Timer: records instances; callback fires on .fire()."""
    created = []

    class FakeTimer:
        def __init__(self, delay, function, args=(), kwargs=None):
            self.delay = delay
            self.function = function
            self.args = args
            self.kwargs = kwargs or {}
            self.cancelled = False
            created.append(self)

        def start(self):
            pass

        def cancel(self):
            self.cancelled = True

        def fire(self):
            if not self.cancelled:
                self.function(*self.args, **self.kwargs)

    return FakeTimer, created


class DebouncedBroadcastTests(TestCase):
    def setUp(self):
        self.user = make_user(username="judge1")
        self.judge = make_judge(name="Judge One", user=self.user)
        self.rnd = make_round(max_score=10)
        self.cand_a = make_candidate(number=1, name="Alice")
        self.cand_b = make_candidate(number=2, name="Bea")
        self.client.force_login(self.user)

    def tearDown(self):
        # The module-level debounce handle is process state; never leak it.
        broadcast_module._timer = None

    def _submit(self, candidate, value):
        return post_json(self.client, reverse("tabapp:score_submit"), {
            "round": self.rnd.id,
            "candidate": candidate.id,
            "value": value,
        })

    def test_rapid_submissions_produce_a_single_broadcast(self):
        FakeTimer, timers = make_fake_timer()
        with mock.patch("tabapp.broadcast.threading.Timer", FakeTimer), \
             mock.patch("tabapp.broadcast.broadcast_board") as broadcast:
            for i in range(5):
                resp = self._submit(self.cand_a, 5 + i)
                self.assertEqual(resp.status_code, 200)
            # Five submissions scheduled five timers, none fired yet.
            self.assertEqual(len(timers), 5)
            self.assertEqual(broadcast.call_count, 0)
            # Every earlier timer was superseded by the next submission.
            self.assertTrue(all(t.cancelled for t in timers[:-1]))
            self.assertFalse(timers[-1].cancelled)
            # Firing the surviving timer yields exactly one fan-out.
            timers[-1].fire()
            self.assertEqual(broadcast.call_count, 1)

    def test_the_single_broadcast_carries_the_latest_leaderboard(self):
        FakeTimer, timers = make_fake_timer()
        with mock.patch("tabapp.broadcast.threading.Timer", FakeTimer), \
             mock.patch("tabapp.broadcast.broadcast_board") as broadcast:
            self._submit(self.cand_a, 7)
            self._submit(self.cand_b, 9)
            self.assertEqual(len(timers), 2)
            self.assertTrue(timers[0].cancelled)
            timers[-1].fire()
        self.assertEqual(broadcast.call_count, 1)
        sent = broadcast.call_args.args[0]
        totals = {row["name"]: row["grand_total"] for row in sent}
        # Bea's final score (9) must be reflected; no stale batch won.
        self.assertEqual(float(totals["Bea"]), 9.0)
        self.assertEqual(float(totals["Alice"]), 7.0)

    def test_submitting_judge_gets_fresh_leaderboard_in_response(self):
        # Debounce only delays the fan-out to OTHER devices; the HTTP response
        # stays synchronous so the submitting judge sees their change at once.
        FakeTimer, _timers = make_fake_timer()
        with mock.patch("tabapp.broadcast.threading.Timer", FakeTimer), \
             mock.patch("tabapp.broadcast.broadcast_board"):
            resp = self._submit(self.cand_a, 8)
        body = resp.json()
        self.assertTrue(body["ok"])
        row = next(r for r in body["leaderboard"] if r["name"] == "Alice")
        self.assertEqual(float(row["grand_total"]), 8.0)

    def test_debounce_helper_never_drops_the_final_state(self):
        from tabapp.broadcast import schedule_broadcast

        FakeTimer, timers = make_fake_timer()
        with mock.patch("tabapp.broadcast.threading.Timer", FakeTimer), \
             mock.patch("tabapp.broadcast.broadcast_board") as broadcast:
            for i in range(4):
                schedule_broadcast([{"grand_total": i}], delay=0.3)
            self.assertEqual(len(timers), 4)
            self.assertTrue(all(t.delay == 0.3 for t in timers))
            self.assertEqual(broadcast.call_count, 0)
            self.assertTrue(all(t.cancelled for t in timers[:-1]))
            timers[-1].fire()
            self.assertEqual(broadcast.call_count, 1)
            self.assertEqual(broadcast.call_args.args[0], [{"grand_total": 3}])
