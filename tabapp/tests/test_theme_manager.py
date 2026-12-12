"""Theme manager on Event Settings: CRUD, validation, Apply-copy semantics.

The old preset-swatch + save_theme JSON flow was removed wholesale; these tests
cover the ColorTheme model (clean(), palette_items()) and the theme_action POST
dispatch on /manage/settings/ (create/update/apply/delete).
"""
from django.core.exceptions import ValidationError
from django.test import Client, TestCase
from django.urls import reverse

from tabapp.models import Brand, ColorTheme, THEME_PALETTE_KEYS

from .helpers import make_judge, make_user


def staff_client(username="boss"):
    user = make_user(username=username, role="admin", is_staff=True)
    client = Client()
    client.force_login(user)
    return client


VALID_PALETTE = {
    "primary": "#111827",
    "accent": "#f97316",
    "bg": "#f5f6f8",
    "surface": "#ffffff",
    "surface-2": "#f3f4f6",
    "text": "#111827",
}


def theme_form(**overrides):
    """A full create-form POST payload; overrides replace individual fields."""
    data = {"theme_action": "create", "theme_name": "Sunset"}
    data.update({f"pal_{key}": value for key, value in VALID_PALETTE.items()})
    data.update(overrides)
    return data


class SeedThemeTests(TestCase):
    def test_four_presets_seeded_with_style_css_values(self):
        # Migration 0014 seeds honest style.css palettes (the old "Default"
        # swatch was actually Midnight's colors — these rows replace them).
        guild = ColorTheme.objects.get(name="Guild")
        self.assertEqual(guild.palette["accent"], "#f97316")
        self.assertEqual(guild.palette["bg"], "#f5f6f8")
        midnight = ColorTheme.objects.get(name="Midnight")
        self.assertEqual(midnight.palette["bg"], "#0b1020")
        self.assertEqual(midnight.palette["text"], "#e6edf7")  # theme-night light text
        for name in ("Emerald", "Royal"):
            theme = ColorTheme.objects.get(name=name)
            self.assertEqual(sorted(theme.palette), sorted(THEME_PALETTE_KEYS))


class ColorThemeModelTests(TestCase):
    def test_clean_accepts_valid_palette(self):
        ColorTheme(name="Ok", palette=dict(VALID_PALETTE)).clean()

    def test_clean_rejects_missing_keys(self):
        palette = dict(VALID_PALETTE)
        del palette["surface-2"]
        with self.assertRaises(ValidationError):
            ColorTheme(name="Bad", palette=palette).clean()

    def test_clean_rejects_non_hex_values(self):
        palette = dict(VALID_PALETTE, accent="red")
        with self.assertRaises(ValidationError):
            ColorTheme(name="Bad", palette=palette).clean()

    def test_palette_items_is_poison_resistant(self):
        # Hand-mangled DB row (non-dict) must not crash the settings render.
        theme = ColorTheme(name="Mangled", palette="not-a-dict")
        self.assertEqual(
            theme.palette_items(), [(key, "") for key in THEME_PALETTE_KEYS]
        )


class ThemeManagerViewTests(TestCase):
    def setUp(self):
        self.brand = Brand.objects.get_or_create(pk=1)[0]
        self.url = reverse("tabapp:admin_settings")

    def test_page_lists_themes_with_swatches_and_inputs(self):
        ColorTheme.objects.create(name="Sunset", palette=dict(VALID_PALETTE))
        resp = staff_client().get(self.url)
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Sunset")
        self.assertContains(resp, 'name="pal_surface-2"')  # all six swatches editable
        self.assertContains(resp, VALID_PALETTE["accent"])

    def test_create_valid_theme(self):
        resp = staff_client().post(self.url, theme_form())
        self.assertRedirects(resp, self.url)
        theme = ColorTheme.objects.get(name="Sunset")
        self.assertEqual(theme.palette, VALID_PALETTE)

    def test_create_normalizes_case_and_expands_shorthand(self):
        # <input type=color> always emits 6-digit lowercase; hand-typed values
        # may not be. Normalize so every stored palette round-trips the UI.
        overrides = {f"pal_{k}": v.upper() for k, v in VALID_PALETTE.items()}
        overrides["pal_accent"] = "#F97316"
        overrides["pal_bg"] = "#abc"
        resp = staff_client().post(self.url, theme_form(**overrides))
        self.assertRedirects(resp, self.url)
        theme = ColorTheme.objects.get(name="Sunset")
        self.assertEqual(theme.palette["accent"], "#f97316")
        self.assertEqual(theme.palette["bg"], "#aabbcc")

    def test_create_with_bad_hex_is_rejected(self):
        resp = staff_client().post(
            self.url, theme_form(**{"pal_primary": "javascript:alert(1)"})
        )
        self.assertRedirects(resp, self.url)
        self.assertFalse(ColorTheme.objects.filter(name="Sunset").exists())

    def test_create_with_blank_or_duplicate_name_is_rejected(self):
        client = staff_client()
        client.post(self.url, theme_form(theme_name="   "))
        self.assertFalse(ColorTheme.objects.filter(name="Sunset").exists())
        ColorTheme.objects.create(name="Taken", palette=dict(VALID_PALETTE))
        resp = client.post(self.url, theme_form(theme_name="Taken"))
        self.assertRedirects(resp, self.url)
        self.assertEqual(ColorTheme.objects.filter(name="Taken").count(), 1)

    def test_update_renames_and_recolors(self):
        theme = ColorTheme.objects.create(name="Old", palette=dict(VALID_PALETTE))
        resp = staff_client().post(
            self.url,
            {"theme_action": "update", "theme_id": theme.pk, "theme_name": "New",
             **{f"pal_{k}": "#000102" for k in THEME_PALETTE_KEYS}},
        )
        self.assertRedirects(resp, self.url)
        theme.refresh_from_db()
        self.assertEqual(theme.name, "New")
        self.assertEqual(theme.palette["primary"], "#000102")

    def test_update_allows_keeping_own_name(self):
        theme = ColorTheme.objects.create(name="Same", palette=dict(VALID_PALETTE))
        staff_client().post(
            self.url,
            {"theme_action": "update", "theme_id": theme.pk, "theme_name": "Same",
             **{f"pal_{k}": VALID_PALETTE[k] for k in THEME_PALETTE_KEYS}},
        )
        theme.refresh_from_db()
        self.assertEqual(theme.name, "Same")  # exclude(pk=...) keeps self-collision legal

    def test_apply_copies_palette_onto_brand(self):
        theme = ColorTheme.objects.create(name="Sunset", palette=dict(VALID_PALETTE))
        old = dict(self.brand.palette)
        resp = staff_client().post(
            self.url, {"theme_action": "apply", "theme_id": theme.pk}
        )
        self.assertRedirects(resp, self.url)
        self.brand.refresh_from_db()
        self.assertEqual(self.brand.palette, VALID_PALETTE)
        self.assertNotEqual(old, VALID_PALETTE)

    def test_apply_is_delete_safe_and_detached_from_theme(self):
        # Apply copies (no FK): deleting the theme later must not touch the brand.
        client = staff_client()
        theme = ColorTheme.objects.create(name="Sunset", palette=dict(VALID_PALETTE))
        client.post(self.url, {"theme_action": "apply", "theme_id": theme.pk})
        client.post(self.url, {"theme_action": "delete", "theme_id": theme.pk})
        self.assertFalse(ColorTheme.objects.filter(pk=theme.pk).exists())
        self.brand.refresh_from_db()
        self.assertEqual(self.brand.palette, VALID_PALETTE)

    def test_apply_rejects_malformed_theme_palette(self):
        # Hand-mangled DB row: shape guard keeps the live brand untouched.
        theme = ColorTheme.objects.create(name="Mangled", palette=[1, 2])
        old = dict(self.brand.palette)
        staff_client().post(self.url, {"theme_action": "apply", "theme_id": theme.pk})
        self.brand.refresh_from_db()
        self.assertEqual(self.brand.palette, old)

    def test_delete_removes_only_the_theme_row(self):
        theme = ColorTheme.objects.create(name="Sunset", palette=dict(VALID_PALETTE))
        staff_client().post(self.url, {"theme_action": "delete", "theme_id": theme.pk})
        self.assertFalse(ColorTheme.objects.filter(pk=theme.pk).exists())

    def test_judge_cannot_touch_theme_actions(self):
        # The route is staff-gated before dispatch; a judge's crafted POST is
        # bounced and nothing is created or applied.
        judge_user = make_user(username="jane")
        client = Client()
        client.force_login(judge_user)
        old = dict(self.brand.palette)
        resp = client.post(self.url, theme_form())
        self.assertRedirects(resp, reverse("tabapp:board"), fetch_redirect_response=False)
        self.assertFalse(ColorTheme.objects.filter(name="Sunset").exists())
        self.brand.refresh_from_db()
        self.assertEqual(self.brand.palette, old)

    def test_judges_page_still_renders_for_progress_links(self):
        # Sanity: judge identities unrelated to themes keep working.
        make_judge(name="Ada")
        resp = staff_client().get(reverse("tabapp:admin_judges"))
        self.assertEqual(resp.status_code, 200)