"""Root URL configuration. Admin is staff-only (board visibility)."""
from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path("admin/", admin.site.urls),
    path("", include("tabapp.urls")),
]
