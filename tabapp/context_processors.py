"""Template context shared by every render.

base.html needs `brand` (navbar event name) and `css_vars` (palette injection)
on every page. Passing them per view is easy to forget — the admin screens used
to fall back to "Pageant Tabulation" and lose the brand palette. Injecting once
here means no screen can drift; views that pass them explicitly simply override
these values with the same data.

`setup_proto_variant` is only populated when the throwaway setup-workflow
prototype flag is on (settings.SETUP_PROTOTYPE / TABULATION_SETUP_PROTO=1) and
the URL carries a valid ?variant=A|B|C|D. Off by default, so production never
emits the prototype CSS/JS/switcher.
"""
from django.conf import settings

from .services import current_brand, serialize_palette

SETUP_PROTO_VARIANTS = {"A", "B", "C", "D"}


def brand_context(request):
    brand = current_brand()
    variant = None
    if getattr(settings, "SETUP_PROTOTYPE", False):
        raw = (request.GET.get("variant") or "").upper()
        if raw in SETUP_PROTO_VARIANTS:
            variant = raw
    return {
        "brand": brand,
        "css_vars": serialize_palette(brand.palette),
        "setup_proto_variant": variant,
    }
