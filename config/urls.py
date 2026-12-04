"""Root URL configuration. Admin is staff-only (board visibility)."""
from django.conf import settings
from django.contrib import admin
from django.urls import include, path, re_path
from django.views.static import serve

urlpatterns = [
    path("admin/", admin.site.urls),
    path("", include("tabapp.urls")),
]

# Serve uploaded media (brand logo/background) straight from disk. Deliberate for a
# LAN-only appliance: daphne/runserver don't serve files themselves, and
# django.conf.urls.static.static() turns itself off when DEBUG=False — which would
# silently 404 every background image on event night. Read-only view; path traversal
# is guarded by the view itself.
urlpatterns += [
    re_path(r"^media/(?P<path>.*)$", serve, {"document_root": settings.MEDIA_ROOT}),
]