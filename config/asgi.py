"""ASGI entrypoint — serves HTTP + the live-board WebSocket."""
import os
from django.core.asgi import get_asgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

django_asgi_app = get_asgi_application()

from channels.auth import AuthMiddlewareStack  # noqa: E402
from channels.routing import ProtocolURLRouter, Route  # noqa: E402
from tabapp.consumers import BoardConsumer  # noqa: E402

websocket_urlpatterns = [
    path("ws/board/", BoardConsumer.as_asgi()),
]

application = ProtocolURLRouter(websocket_urlpatterns)
application = django_asgi_app + application
