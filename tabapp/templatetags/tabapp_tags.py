"""Template filters for the Local Tabulation app."""
from django import template

register = template.Library()


@register.filter
def palette_vars(palette):
    """Return a CSS custom-property string from a brand palette dict."""
    return " ".join(f"{k}:{v}" for k, v in (palette or {}).items())


@register.filter
def safejson(value):
    """Render a value as a JSON literal safe inside an HTML <script>."""
    return json.dumps(value, ensure_ascii=False)
