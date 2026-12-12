"""Seed the four starting color themes with honest style.css values.

The old settings page offered four preset swatches (Default/Dark/Green/
Purple) whose colors were invented and matched nothing in the stylesheet —
the "Default" swatch was actually Midnight's palette, not the app default.
These rows replace them with palettes taken verbatim from style.css:

  Guild     = :root defaults (the app's default look)
  Midnight  = body.theme-dark (+ theme-night light text)
  Emerald   = body.theme-emerald (light family: white surface, :root text)
  Royal     = body.theme-royal  (light family: white surface, :root text)

All four are ordinary editable/deletable rows afterwards. Forward is
idempotent (get_or_create); reverse deletes by name only.
"""
from django.db import migrations

SEED_THEMES = [
    ("Guild", {
        "primary": "#111827", "accent": "#f97316", "bg": "#f5f6f8",
        "surface": "#ffffff", "surface-2": "#f3f4f6", "text": "#111827",
    }),
    ("Midnight", {
        "primary": "#1f6feb", "accent": "#f97316", "bg": "#0b1020",
        "surface": "#141b2e", "surface-2": "#1c2740", "text": "#e6edf7",
    }),
    ("Emerald", {
        "primary": "#047857", "accent": "#059669", "bg": "#ecfdf5",
        "surface": "#ffffff", "surface-2": "#d1fae5", "text": "#111827",
    }),
    ("Royal", {
        "primary": "#6d28d9", "accent": "#7c3aed", "bg": "#faf5ff",
        "surface": "#ffffff", "surface-2": "#ede9fe", "text": "#111827",
    }),
]


def seed_themes(apps, schema_editor):
    ColorTheme = apps.get_model("tabapp", "ColorTheme")
    for name, palette in SEED_THEMES:
        ColorTheme.objects.get_or_create(name=name, defaults={"palette": palette})


def unseed_themes(apps, schema_editor):
    ColorTheme = apps.get_model("tabapp", "ColorTheme")
    ColorTheme.objects.filter(name__in=[name for name, _ in SEED_THEMES]).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("tabapp", "0013_colortheme"),
    ]

    operations = [
        migrations.RunPython(seed_themes, unseed_themes),
    ]