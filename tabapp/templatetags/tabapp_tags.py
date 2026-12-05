"""Template filters for the Local Tabulation app."""
import json

from django import template
from django.utils.safestring import mark_safe

register = template.Library()


@register.filter
def palette_vars(palette):
    """Return a CSS custom-property string from a brand palette dict."""
    return " ".join(f"{k}:{v}" for k, v in (palette or {}).items())


@register.filter
def safejson(value):
    """Render a value as a JSON literal safe inside an HTML <script>.

    Two hazards when embedding JSON in inline JS:
      1. Autoescape would turn every `"` into `&#34;` — entities are NOT
         decoded inside <script>, so that is a JS syntax error which kills
         every handler on the page. mark_safe keeps the quotes raw.
      2. A string value containing `</script>` could close the block early.
         `<`, `>` and `&` can only occur inside JSON string values (never in
         structural characters), so escaping them as \\u003c / \\u003e / \\u0026
         is always valid JSON and neutralizes the breakout.
    """
    raw = json.dumps(value, ensure_ascii=False)
    safe = raw.replace("&", "\\u0026").replace("<", "\\u003c").replace(">", "\\u003e")
    return mark_safe(safe)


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
