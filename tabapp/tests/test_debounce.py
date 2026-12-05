"""Broadcast debouncing (ticket #18).

Rapid judge submissions must collapse into ONE WebSocket fan-out, and the
broadcast that finally fires must carry the *latest* leaderboard (debounce
batches, it never drops state). Timing margins are generous on purpose:
the debounce window is 200 ms and tests wait >= 600 ms.
"""
import json
import time
from unittest import mock

from django.test import TestCase
from django.urls import reverse

from .helpers import make_candidate, make_judge, make_round, make_user


def post_json(client, url, payload):
    return client.post(url, data=json.dumps(payload), content_type="application/json")


class DebouncedBroadcastTests(TestCase):
    def setUp(self):
        self.user = make_user(username="judge1")
        self.judge = make_judge(name="Judge One", user=self.user)
        self.rnd = make_round(max_score=10)
        self.cand_a = make_candidate(number=1, name="Alice")
        self.cand_b = make_candidate(number=2, name="Bea")
        self.client.force_login(self.user)

    def _submit(self, candidate, value):
        return post_json(self.client, reverse("tabapp:score_submit"), {
            "round": self.rnd.id,
            "candidate": candidate.id,
            "value": value,
        })

    def test_rapid_submissions_produce_a_single_broadcast(self):
        with mock.patch("tabapp.consumers.broadcast_board") as broadcast:
            for i in range(5):
                resp = self._submit(self.cand_a, 5 + i)
                self.assertEqual(resp.status_code, 200)
            # Nothing has fired yet inside the debounce window.
            self.assertEqual(broadcast.call_count, 0)
            time.sleep(0.6)
            self.assertEqual(broadcast.call_count, 1)

    def test_the_single_broadcast_carries_the_latest_leaderboard(self):
        with mock.patch("tabapp.consumers.broadcast_board") as broadcast:
            self._submit(self.cand_a, 7)
            last = self._submit(self.cand_b, 9)
            time.sleep(0.6)
        self.assertEqual(broadcast.call_count, 1)
        sent = broadcast.call_args.args[0]
        totals = {row["name"]: row["grand_total"] for row in sent}
        # Bea's final score (9) must be reflected — no stale batch won.
        self.assertEqual(float(totals["Bea"]), 9.0)

    def test_submitting_judge_gets_fresh_leaderboard_in_response(self):
        # Debounce only delays the fan-out to OTHER devices; the HTTP response
        # stays synchronous so the submitting judge sees their change at once.
        with mock.patch("tabapp.consumers.broadcast_board"):
            resp = self._submit(self.cand_a, 8)
        body = resp.json()
        self.assertTrue(body["ok"])
        row = next(r for r in body["leaderboard"] if r["name"] == "Alice")
        self.assertEqual(float(row["grand_total"]), 8.0)

    def test_debounce_helper_never_drops_the_final_state(self):
        from tabapp.views import _debounced_broadcast

        with mock.patch("tabapp.consumers.broadcast_board") as broadcast:
            for i in range(4):
                _debounced_broadcast([{"grand_total": i}], delay=0.3)
            self.assertEqual(broadcast.call_count, 0)
            time.sleep(0.7)
        self.assertEqual(broadcast.call_count, 1)
        self.assertEqual(broadcast.call_args.args[0], [{"grand_total": 3}])
