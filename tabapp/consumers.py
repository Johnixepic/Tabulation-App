"""WebSocket consumer for the live board.

Judges write via plain HTTP (idempotent). Whenever a score changes, views broadcast
the recomputed leaderboard to every device on the `board` channel group here.
Uses the default InMemoryChannelLayer (one ASGI process — fine for LAN).
"""
from channels.generic.websocket import AsyncJsonWebsocketConsumer
from channels.layers import get_channel_layer
from asgiref.sync import async_to_sync

CHANNEL_GROUP = "board"


class BoardConsumer(AsyncJsonWebsocketConsumer):
    async def connect(self):
        # Only allow authenticated users to see the live board.
        if not self.scope["user"].is_authenticated:
            await self.close()
            return
        self.group_name = CHANNEL_GROUP
        await self.channel_layer.group_add(self.group_name, self.channel)
        await self.accept()

    async def disconnect(self, code):
        await self.channel_layer.group_discard(self.group_name, self.channel)

    async def receive_json(self, data, **kwargs):
        # Client can request an immediate snapshot on connect.
        from tabapp.services import compute_leaderboard
        await self.send_json({"leaderboard": compute_leaderboard()})

    async def board_message(self, event):
        """Forward a leaderboard broadcast to this client."""
        await self.send_json({"leaderboard": event["leaderboard"]})


def broadcast_board(leaderboard):
    """Push a fresh leaderboard to all connected board clients."""
    layer = get_channel_layer()
    if layer is None:
        return
    async_to_sync(layer.group_send)(
        CHANNEL_GROUP,
        {"type": "board.message", "leaderboard": leaderboard},
    )
