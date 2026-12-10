"""Template context shared by every render.

base.html needs `brand` (navbar event name) and `css_vars` (palette injection)
on every page. Passing them per view is easy to forget — the admin screens used
to fall back to "Pageant Tabulation" and lose the brand palette. Injecting once
here means no screen can drift; views that pass them explicitly simply override
these values with the same data.
"""
from .services import current_brand, serialize_palette


def brand_context(request):
    brand = current_brand()
    return {
        "brand": brand,
        "css_vars": serialize_palette(brand.palette),
    }
