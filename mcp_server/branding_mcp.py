"""MCP server (Option A) — lets an AI agent customize the app's branding/theme.

Runs alongside Django on the same machine and drives the ORM directly (shared
SQLite file). Exposes tools: get_settings, set_pageant, set_palette, update_logo.

Run:  python -m mcp_server.run   (or: fastmcp run mcp_server.branding_mcp:server)
Security: this process has full DB access — keep it on a trusted LAN and restrict
who can launch it / see its tools. Do NOT expose it to the public internet.
"""
import os
import sys

# Make the Django project importable from this script location.
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

import django
django.setup()

from mcp.server.fastmcp import FastMCP  # type: ignore

from tabapp.models import Brand


server = FastMCP("tabulation-branding")


@server.tool()
def get_settings():
    """Return the current branding settings (name, slogan, palette, logo, board visibility)."""
    b = Brand.objects.get(pk=1)
    return {
        "pageant_name": b.pageant_name,
        "slogan": b.slogan,
        "palette": b.palette,
        "board_public": b.board_public,
        "logo_url": (b.logo.url if b.logo else None),
    }


@server.tool()
def set_pageant(pageant_name: str, slogan: str = "") -> str:
    """Set the pageant title and tagline shown on every screen."""
    Brand.objects.update_or_create(pk=1, defaults={"pageant_name": pageant_name, "slogan": slogan})
    return f"Pageant set to '{pageant_name}'."


@server.tool()
def set_palette(primary: str = "", accent: str = "", bg: str = "", surface: str = "", text: str = "") -> str:
    """Override palette colors (CSS variables). Empty strings leave a color unchanged.

    Colors are hex strings, e.g. '#1f6feb'. Available keys: primary, accent, bg,
    surface, text.
    """
    b = Brand.objects.get(pk=1)
    palette = dict(b.palette or {})
    for key in ("primary", "accent", "bg", "surface", "text"):
        val = locals()[key]
        if val:
            palette[key] = val
    Brand.objects.update_or_create(pk=1, defaults={"palette": palette})
    return "Palette updated."


@server.tool()
def update_logo(file_path: str) -> str:
    """Upload and set the pageant logo from a local file path."""
    if not os.path.isfile(file_path):
        return f"error: file not found: {file_path}"
    Brand.objects.update_or_create(pk=1, defaults={"logo": os.path.basename(file_path)})
    # Move the actual file into the media storage (media/brand/<name>).
    import shutil
    from django.conf import settings
    dest_dir = os.path.join(settings.MEDIA_ROOT, "brand")
    os.makedirs(dest_dir, exist_ok=True)
    dest = os.path.join(dest_dir, os.path.basename(file_path))
    try:
        shutil.copyfile(file_path, dest)
    except Exception as e:  # pragma: no cover
        return f"error copying file: {e}"
    return "Logo updated."


@server.tool()
def set_board_public(public: bool) -> str:
    """Control whether the live board is visible to non-staff on the LAN."""
    Brand.objects.update_or_create(pk=1, defaults={"board_public": bool(public)})
    return f"Board public = {bool(public)}."


if __name__ == "__main__":
    server.run()
