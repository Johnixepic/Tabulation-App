"""WebSocket board consumer tests.

No database access here: `current_brand` / `compute_leaderboard` are patched, so
these run under SimpleTestCase and only exercise the consumer's gating +
snapshot behaviour (the full WS path is covered by the LAN E2E checklist).
"""
import asyncio
import json
from unittest.mock import Mock, patch

from channels.testing import WebsocketCommunicator
from django.test import SimpleTestCase

from tabapp.broadcast import broadcast_board
from tabapp.consumers import BoardConsumer


def run(coro):
    return asyncio.run(coro)


class BoardConsumerGatingTests(SimpleTestCase):
    """Anonymous clients are only let in when the brand marks the board public."""

    def _connect(self, board_public, scope_user=None):
        async def go():
            comm = WebsocketCommunicator(BoardConsumer.as_asgi(), "/ws/board/")
            if scope_user is not None:
                comm.scope["user"] = scope_user
            with patch("tabapp.services.current_brand") as brand_mock, patch(
                "tabapp.services.compute_leaderboard", return_value=[]
            ):
                brand_mock.return_value = Mock(board_public=board_public)
                connected, _subprotocol = await comm.connect()
                first = await comm.receive_output(1) if connected else None
                if connected:
                    await comm.disconnect()
            return connected, first

        return run(go())

    def test_anonymous_rejected_when_board_private(self):
        connected, first = self._connect(board_public=False)
        self.assertFalse(connected)
        self.assertIsNone(first)

    def test_anonymous_accepted_when_board_public(self):
        connected, first = self._connect(board_public=True)
        self.assertTrue(connected)
        # Immediate snapshot on connect so a freshly opened board renders.
        self.assertEqual(json.loads(first["text"]), {"leaderboard": []})

    def test_authenticated_user_bypasses_public_flag(self):
        user = Mock(is_authenticated=True)
        connected, first = self._connect(board_public=False, scope_user=user)
        self.assertTrue(connected)
        self.assertIsNotNone(first)

    def test_authenticated_judge_rejected_even_when_public(self):
        # The public flag is for anonymous big screens; a logged-in judge
        # account must not be able to sniff the leaderboard over WS.
        user = Mock(is_authenticated=True, is_staff=False)
        connected, first = self._connect(board_public=True, scope_user=user)
        self.assertFalse(connected)

    def test_disconnect_after_rejected_connect_is_safe(self):
        # A disconnect event can arrive for a socket that was closed before
        # accept; the consumer must not crash on the missing group_name.
        async def go():
            comm = WebsocketCommunicator(BoardConsumer.as_asgi(), "/ws/board/")
            with patch("tabapp.services.current_brand") as brand_mock, patch(
                "tabapp.services.compute_leaderboard", return_value=[]
            ):
                brand_mock.return_value = Mock(board_public=False)
                connected, _ = await comm.connect()
                self.assertFalse(connected)
                await comm.disconnect()  # must not raise

        run(go())


class BoardConsumerSnapshotTests(SimpleTestCase):
    def test_stray_frames_produce_no_output_and_no_recompute(self):
        # The board is push-only (board.js never sends). With no receive_json
        # override, a stray client frame — even from an anonymous LAN device —
        # must not trigger a leaderboard recompute or produce any output; the
        # Channels base class no-ops it for free.
        async def go():
            comm = WebsocketCommunicator(BoardConsumer.as_asgi(), "/ws/board/")
            comm.scope["user"] = Mock(is_authenticated=True)
            with patch("tabapp.services.compute_leaderboard", return_value=[]) as board_mock:
                connected, _ = await comm.connect()
                self.assertTrue(connected)
                snapshot = await comm.receive_output(1)  # the connect snapshot
                self.assertEqual(json.loads(snapshot["text"]), {"leaderboard": []})
                self.assertEqual(board_mock.call_count, 1)  # only the connect snapshot

                await comm.send_json_to({"action": "refresh"})  # stray frame
                self.assertTrue(await comm.receive_nothing(timeout=0.5))
                self.assertEqual(board_mock.call_count, 1)  # no recompute from the stray frame
                await comm.disconnect()

        run(go())


class BroadcastBoardTests(SimpleTestCase):
    def test_broadcast_board_runs_on_real_channel_layer(self):
        # Smoke test of the sync->async bridge every score submit relies on:
        # group_send to an empty group must not raise.
        broadcast_board([{"rank": 1, "name": "Alice"}])