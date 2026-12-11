"""WebSocket consumer for the live board.

Judges write via plain HTTP (idempotent); the fan-out of fresh leaderboards
lives in `tabapp.broadcast` (debounced, failure-reported). This consumer only
gates access and forwards group messages to clients. It deliberately does NOT
override `receive_json`: the Channels base class no-ops inbound frames, so a
stray or malicious frame costs nothing instead of triggering an unthrottled
leaderboard recompute that any anonymous LAN client could spam (the board is
push-only — the client never sends anything). Uses the default
InMemoryChannelLayer (one ASGI process, fine for LAN).
"""
from channels.generic.websocket import AsyncJsonWebsocketConsumer
from asgiref.sync import sync_to_async

from tabapp.broadcast import CHANNEL_GROUP


class BoardConsumer(AsyncJsonWebsocketConsumer):
    async def connect(self):
        # Authenticated users always allowed. Anonymous clients are allowed only
        # when the brand marks the board public (big-screen use on event night).
        user = self.scope.get("user")
        authenticated = bool(user and user.is_authenticated)
        if authenticated and not user.is_staff:
            # Judge accounts must not be able to sniff the leaderboard over
            # WS even when the brand marks the board public; the flag is for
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

    # No receive_json override on purpose: stray inbound frames are no-ops
    # (Channels base class), not recompute triggers. See module docstring.

    async def board_message(self, event):
        """Forward a leaderboard broadcast to this client."""
        await self.send_json({"leaderboard": event["leaderboard"]})
