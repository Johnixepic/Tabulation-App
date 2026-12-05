"""Template filters for the Local Tabulation app."""
import json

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


@register.filter
def get_value(mapping, key):
    """Look up mapping[key] as a string, returning blank if missing.

    Template-safe replacement for {{ values.c.pk }} which cannot index a dict
    by the loop variable inside {% for %}.
    """
    try:
        return str(mapping[str(key)])
    except (KeyError, TypeError, ValueError):
        return ""


@register.simple_tag(takes_context=True)
def body_classes(context):
    """Classes for <body> from the logged-in user's saved preferences.

    Anonymous visitors get an empty string, so the CSS :root defaults
    (Programmers Guild theme) apply untouched.
    """
    user = context.get("user")
    classes = []
    if getattr(user, "theme", None) == "dark":
        classes.append("theme-dark")
    if getattr(user, "text_size", None) == "large":
        classes.append("textsize-large")
    return " ".join(classes)
