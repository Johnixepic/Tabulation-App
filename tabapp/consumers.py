"""WebSocket consumer for the live board.

Judges write via plain HTTP (idempotent). Whenever a score changes, views broadcast
the recomputed leaderboard to every device on the `board` channel group here.
Uses the default InMemoryChannelLayer (one ASGI process — fine for LAN).
"""
from channels.generic.websocket import AsyncJsonWebsocketConsumer
from channels.layers import get_channel_layer
from asgiref.sync import async_to_sync, sync_to_async

CHANNEL_GROUP = "board"


class BoardConsumer(AsyncJsonWebsocketConsumer):
    async def connect(self):
        # Authenticated users always allowed. Anonymous clients are allowed only
        # when the brand marks the board public (big-screen use on event night).
        user = self.scope.get("user")
        authenticated = bool(user and user.is_authenticated)
        if authenticated and not user.is_staff:
            # Judge accounts must not be able to sniff the leaderboard over
            # WS even when the brand marks the board public — the flag is for
            # anonymous big-screen clients, matching the HTTP view gating.
            await self.close(code=4403)
            return
        if not authenticated:
            from tabapp.services import current_brand
            brand = await sync_to_async(current_brand)()
            if not brand.board_public:
                await self.close(code=4401)
                return
        self.group_name = CHANNEL_GROUP
        await self.channel_layer.group_add(self.group_name, self.channel_name)
        await self.accept()
        # Send an immediate snapshot so a freshly opened board renders without
        # waiting for the next score submission.
        from tabapp.services import compute_leaderboard
        leaderboard = await sync_to_async(compute_leaderboard)()
        await self.send_json({"leaderboard": leaderboard})

    async def disconnect(self, code):
        # group_name is only set once connect() passes the auth gate; a
        # disconnect event can still arrive for a rejected/half-open socket.
        group_name = getattr(self, "group_name", None)
        if group_name is not None:
            await self.channel_layer.group_discard(group_name, self.channel_name)

    async def receive_json(self, data, **kwargs):
        # Client can request an immediate snapshot on connect.
        from tabapp.services import compute_leaderboard
        leaderboard = await sync_to_async(compute_leaderboard)()
        await self.send_json({"leaderboard": leaderboard})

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
