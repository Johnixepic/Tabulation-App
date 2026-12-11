"""Broadcast failure reporting (ticket #2).

The delivery contract: a broadcast that fails never raises into the score path,
but is always reported — logged at ERROR and counted in health() until the next
success clears it. These tests drive the real machinery with the channel layer
stubbed, so both failure shapes (layer missing, send raising) are exercised for
real; the debounce batching itself lives in test_debounce.py.
"""
from unittest import mock

from django.test import SimpleTestCase, TestCase
from django.urls import reverse

import tabapp.broadcast as broadcast_module
from tabapp.broadcast import broadcast_board, health

from .helpers import make_user


def clear_health():
    """Reset the module-global counters between tests."""
    with broadcast_module._lock:
        broadcast_module._consecutive_failures = 0
        broadcast_module._last_failure_at = None


def fail_once():
    """Drive one real failure (layer missing) with logging silenced."""
    with mock.patch("tabapp.broadcast.get_channel_layer", return_value=None):
        with mock.patch.object(broadcast_module.logger, "exception"):
            broadcast_board([{"rank": 1}])


class BroadcastFailureTests(SimpleTestCase):
    def setUp(self):
        clear_health()
        self.addCleanup(clear_health)

    def test_missing_channel_layer_is_reported_not_raised(self):
        with mock.patch("tabapp.broadcast.get_channel_layer", return_value=None):
            with self.assertLogs("tabapp.broadcast", level="ERROR") as logs:
                broadcast_board([{"rank": 1}])  # must not raise
        snapshot = health()
        self.assertTrue(snapshot["failing"])
        self.assertEqual(snapshot["consecutive"], 1)
        self.assertIsNotNone(snapshot["last_failure"])
        self.assertIn("broadcast failed", logs.output[0])

    def test_raising_group_send_is_reported_not_raised(self):
        layer = mock.Mock()
        layer.group_send.side_effect = RuntimeError("layer down")
        with mock.patch("tabapp.broadcast.get_channel_layer", return_value=layer):
            with self.assertLogs("tabapp.broadcast", level="ERROR"):
                broadcast_board([{"rank": 1}])  # must not raise
        self.assertEqual(health()["consecutive"], 1)

    def test_consecutive_failures_accumulate(self):
        layer = mock.Mock()
        layer.group_send.side_effect = RuntimeError("layer down")
        with mock.patch("tabapp.broadcast.get_channel_layer", return_value=layer):
            with mock.patch.object(broadcast_module.logger, "exception"):
                for _ in range(3):
                    broadcast_board([{"rank": 1}])
        self.assertEqual(health()["consecutive"], 3)

    def test_next_success_clears_the_counter(self):
        layer = mock.Mock()
        layer.group_send.side_effect = RuntimeError("layer down")
        with mock.patch("tabapp.broadcast.get_channel_layer", return_value=layer):
            with mock.patch.object(broadcast_module.logger, "exception"):
                broadcast_board([{"rank": 1}])
        self.assertEqual(health()["consecutive"], 1)
        # Real InMemoryChannelLayer send to an empty group: succeeds.
        broadcast_board([{"rank": 1}])
        snapshot = health()
        self.assertFalse(snapshot["failing"])
        self.assertEqual(snapshot["consecutive"], 0)
        self.assertIsNone(snapshot["last_failure"])

    def test_healthy_broadcasts_leave_health_quiet(self):
        broadcast_board([{"rank": 1}])
        self.assertFalse(health()["failing"])


class DashboardBannerTests(TestCase):
    """The banner on /manage/dashboard/ mirrors health(): failing shows, healthy hides."""

    def setUp(self):
        clear_health()
        self.addCleanup(clear_health)
        staff = make_user(username="root", role="admin", is_staff=True)
        self.client.force_login(staff)
        self.url = reverse("tabapp:admin_dashboard")

    def test_banner_hidden_when_healthy(self):
        resp = self.client.get(self.url)
        self.assertEqual(resp.status_code, 200)
        self.assertNotIn("Live board updates failing", resp.content.decode())

    def test_banner_shown_after_a_failure(self):
        fail_once()
        resp = self.client.get(self.url)
        body = resp.content.decode()
        self.assertIn("Live board updates failing", body)
        self.assertIn("1 consecutive", body)

    def test_banner_hidden_again_after_recovery(self):
        fail_once()
        broadcast_board([{"rank": 1}])  # real layer: heals the counter
        resp = self.client.get(self.url)
        self.assertNotIn("Live board updates failing", resp.content.decode())