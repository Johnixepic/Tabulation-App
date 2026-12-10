"""Template filters for the Local Tabulation app."""
import functools
import json
from pathlib import Path

from django import template
from django.utils.safestring import mark_safe

from tabapp.models import User

register = template.Library()

_VERSION_FILE = Path(__file__).resolve().parents[2] / "VERSION"


@functools.lru_cache(maxsize=1)
def _read_version() -> str:
    try:
        return _VERSION_FILE.read_text(encoding="utf-8").strip() or "dev"
    except OSError:
        return "dev"


@register.simple_tag
def app_version() -> str:
    """The release version from the repo-root VERSION file ('dev' if absent)."""
    return _read_version()


@register.filter
def palette_vars(palette):
    """Return a CSS custom-property string from a brand palette dict."""
    return " ".join(f"{k}:{v}" for k, v in (palette or {}).items())


@register.filter
def theme_is_dark(theme) -> bool:
    """True when the theme is a dark one (Midnight or any "<hue>-night")."""
    return User.is_dark_theme(theme)


@register.filter
def safejson(value):
    """Render a value as a JSON literal safe inside an HTML <script>.

    Two hazards when embedding JSON in inline JS:
      1. Autoescape would turn every `"` into `&#34;`, and entities are NOT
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
def flagged_rounds(rounds, flags):
    """Pair each round detail with its best-in-category flag.

    ``compute_leaderboard`` returns ``rounds`` (per-round dicts) and
    ``best_rounds`` (a parallel bool list); templates cannot index one by the
    other's loop variable, so zip them into 2-tuples here. Mismatched lengths
    are handled gracefully (zip stops at the shorter side).
    """
    return list(zip(rounds or [], flags or []))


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

    Every non-default theme renders as ``theme-<slug>`` so the matching CSS
    palette block in style.css applies; the default (guild) theme needs no
    class because the :root defaults already are it. Anonymous visitors get
    an empty string, so the brand palette applies untouched.
    """
    user = context.get("user")
    classes = []
    theme = getattr(user, "theme", None)
    if theme and theme != User.THEME_GUILD:
        classes.append(f"theme-{theme}")
        # Dark-family themes share the dark chrome (black-based shadow, light
        # text/muted, navbar re-skin) via body.theme-night in style.css.
        if User.is_dark_theme(theme):
            classes.append("theme-night")
    if getattr(user, "text_size", None) == "large":
        classes.append("textsize-large")
    return " ".join(classes)
