"""Per-user settings page: theme + text-size preferences, password change.

Covers access control, defaults, saving (incl. atomic validation), the
<body> preference classes rendered by the body_classes template tag, and
brand css_vars now reaching the judge-facing score pages. The password form
shares the route with the preference form; dispatch and validator wiring
are covered by PasswordChangeTests below.
"""
from django.contrib.auth import authenticate
from django.test import TestCase
from django.urls import reverse

from tabapp.models import User

from .helpers import make_user


class UserSettingsAccessTests(TestCase):
    def setUp(self):
        self.judge = make_user(username="judge1")
        self.admin = make_user(username="admin1", role="admin", is_staff=True)

    def test_anonymous_redirected_to_login(self):
        resp = self.client.get(reverse("tabapp:user_settings"))
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/login/", resp["Location"])

    def test_judge_and_admin_can_open_the_page(self):
        for user in (self.judge, self.admin):
            with self.subTest(user=user.username):
                self.client.force_login(user)
                resp = self.client.get(reverse("tabapp:user_settings"))
                self.assertEqual(resp.status_code, 200)
                self.assertContains(resp, 'name="theme"')
                self.assertContains(resp, 'name="text_size"')

    def test_sidebar_links_to_my_settings_for_logged_in_users(self):
        self.client.force_login(self.judge)
        resp = self.client.get(reverse("tabapp:score_home"))
        self.assertContains(resp, reverse("tabapp:user_settings"))


class UserSettingsDefaultsTests(TestCase):
    def test_new_user_defaults_to_guild_theme_normal_text(self):
        user = make_user()
        self.assertEqual(user.theme, User.THEME_GUILD)
        self.assertEqual(user.text_size, User.TEXT_SIZE_NORMAL)

    def test_brand_default_palette_is_programmers_guild(self):
        from tabapp import models

        palette = models._default_brand_palette()
        self.assertEqual(palette["bg"], "#f5f6f8")
        self.assertEqual(palette["primary"], "#111827")
        self.assertEqual(palette["accent"], "#f97316")


class UserSettingsSaveTests(TestCase):
    def setUp(self):
        self.judge = make_user(username="judge1")

    def test_post_updates_preferences_and_redirects(self):
        self.client.force_login(self.judge)
        resp = self.client.post(
            reverse("tabapp:user_settings"),
            {"theme": "dark", "text_size": "large"},
        )
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(resp["Location"], reverse("tabapp:user_settings"))
        self.judge.refresh_from_db()
        self.assertEqual(self.judge.theme, "dark")
        self.assertEqual(self.judge.text_size, "large")

    def test_flash_confirmation_rendered_after_redirect(self):
        self.client.force_login(self.judge)
        resp = self.client.post(
            reverse("tabapp:user_settings"),
            {"theme": "guild", "text_size": "normal"},
            follow=True,
        )
        self.assertContains(resp, "Preferences saved.")

    def test_invalid_values_change_nothing(self):
        self.client.force_login(self.judge)
        resp = self.client.post(
            reverse("tabapp:user_settings"),
            {"theme": "neon", "text_size": "huge"},
        )
        self.assertEqual(resp.status_code, 302)  # PRG redirect even on error
        self.judge.refresh_from_db()
        self.assertEqual(self.judge.theme, User.THEME_GUILD)
        self.assertEqual(self.judge.text_size, User.TEXT_SIZE_NORMAL)

    def test_one_invalid_field_rejects_the_whole_submit(self):
        """Atomic validation: a valid theme + invalid size must not save the theme."""
        self.client.force_login(self.judge)
        self.client.post(
            reverse("tabapp:user_settings"),
            {"theme": "dark", "text_size": "gigantic"},
        )
        self.judge.refresh_from_db()
        self.assertEqual(self.judge.theme, User.THEME_GUILD)
        self.assertEqual(self.judge.text_size, User.TEXT_SIZE_NORMAL)

    def test_get_marks_current_selections_checked(self):
        self.judge.theme = "dark"
        self.judge.save(update_fields=["theme"])
        self.client.force_login(self.judge)
        resp = self.client.get(reverse("tabapp:user_settings"))
        self.assertContains(resp, 'value="dark" checked')
        self.assertNotContains(resp, 'value="guild" checked')


class BodyClassesTests(TestCase):
    def setUp(self):
        self.judge = make_user(username="judge1")

    def test_dark_and_large_render_both_body_classes(self):
        self.judge.theme = "dark"
        self.judge.text_size = "large"
        self.judge.save(update_fields=["theme", "text_size"])
        self.client.force_login(self.judge)
        resp = self.client.get(reverse("tabapp:user_settings"))
        self.assertContains(resp, '<body class="theme-dark theme-night textsize-large">')

    def test_default_user_body_has_no_theme_classes(self):
        self.client.force_login(self.judge)
        resp = self.client.get(reverse("tabapp:user_settings"))
        self.assertContains(resp, '<body class="">')

    def test_anonymous_body_has_no_theme_classes(self):
        resp = self.client.get(reverse("tabapp:login"))
        self.assertContains(resp, '<body class="">')


class ThemeCatalogTests(TestCase):
    """The picker offers all curated palettes (nine light/dark families); every one round-trips."""

    def setUp(self):
        self.judge = make_user(username="judge1")
        self.client.force_login(self.judge)

    def test_eighteen_themes_offered(self):
        self.assertEqual(len(User.THEME_CHOICES), 18)

    def test_every_light_theme_has_a_dark_partner(self):
        """DARK_PARTNERS is symmetric and every partner slug exists in choices."""
        slugs = {slug for slug, _ in User.THEME_CHOICES}
        for light, dark in User.DARK_PARTNERS.items():
            with self.subTest(theme=light):
                self.assertIn(dark, slugs)
                self.assertEqual(User.DARK_PARTNERS[dark], light)
        # Every non-guild slug (except Midnight, Guild's own dark sibling) is
        # covered by the map.
        for slug in slugs:
            with self.subTest(theme=slug):
                self.assertIn(slug, User.DARK_PARTNERS)

    def test_slugs_are_unique_and_fit_the_field(self):
        slugs = [slug for slug, _ in User.THEME_CHOICES]
        self.assertEqual(len(set(slugs)), len(slugs))
        max_len = User._meta.get_field("theme").max_length
        for slug in slugs:
            with self.subTest(theme=slug):
                self.assertLessEqual(len(slug), max_len)

    def test_every_theme_persists(self):
        for slug, _label in User.THEME_CHOICES:
            with self.subTest(theme=slug):
                resp = self.client.post(
                    reverse("tabapp:user_settings"),
                    {"theme": slug, "text_size": "normal"},
                )
                self.assertEqual(resp.status_code, 302)
                self.judge.refresh_from_db()
                self.assertEqual(self.judge.theme, slug)

    def test_non_default_theme_renders_its_body_class(self):
        self.judge.theme = "sapphire"
        self.judge.save(update_fields=["theme"])
        resp = self.client.get(reverse("tabapp:user_settings"))
        self.assertContains(resp, '<body class="theme-sapphire">')

    def test_night_theme_emits_hue_and_shared_dark_class(self):
        self.judge.theme = "sapphire-night"
        self.judge.save(update_fields=["theme"])
        resp = self.client.get(reverse("tabapp:user_settings"))
        self.assertContains(resp, '<body class="theme-sapphire-night theme-night">')

    def test_guild_theme_stays_classless(self):
        """The default theme matches the :root defaults: no body class."""
        resp = self.client.get(reverse("tabapp:user_settings"))
        self.assertContains(resp, '<body class="">')

    def test_settings_page_renders_a_card_for_every_theme(self):
        resp = self.client.get(reverse("tabapp:user_settings"))
        for slug, _label in User.THEME_CHOICES:
            with self.subTest(theme=slug):
                self.assertContains(resp, f'value="{slug}"')

    def test_every_dark_family_has_css_block_and_swatch(self):
        """Model slugs and style.css stay in lockstep (no drift)."""
        from os.path import join, dirname
        css_path = join(dirname(dirname(__file__)), "static", "tabapp", "css", "style.css")
        with open(css_path, encoding="utf-8") as fh:
            css = fh.read()
        dark_slugs = [s for s in User.DARK_PARTNERS if User.is_dark_theme(s)]
        self.assertEqual(len(dark_slugs), 9)  # Midnight + eight *-night siblings
        for slug in dark_slugs:
            with self.subTest(theme=slug):
                self.assertIn(f"body.theme-{slug} ", css)
                self.assertIn(f".swatch-{slug} ", css)

    def test_shared_dark_chrome_and_navbar_ghost_cover_the_family(self):
        from os.path import join, dirname
        css_path = join(dirname(dirname(__file__)), "static", "tabapp", "css", "style.css")
        with open(css_path, encoding="utf-8") as fh:
            css = fh.read()
        self.assertIn("body.theme-night ", css)
        # The neutral navbar ghost-button treatment keys off the shared class.
        self.assertIn("body.theme-night .navbar .btn-ghost", css)


class ScorePagesCarryBrandVarsTests(TestCase):
    """Judge screens must inject the brand palette like board/admin pages do."""

    def setUp(self):
        self.judge = make_user(username="judge1")
        self.client.force_login(self.judge)

    def test_score_home_injects_css_vars(self):
        resp = self.client.get(reverse("tabapp:score_home"))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "--primary:")

    def test_round_scores_injects_css_vars(self):
        from .helpers import make_candidate, make_round

        rnd = make_round()
        make_candidate(number=7)
        resp = self.client.get(reverse("tabapp:score_round", args=[rnd.id]))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "--primary:")


class PasswordChangeTests(TestCase):
    """The password form on /settings/ is staff-only: admins rotate their own;
    judges have no self-service (their passwords change solely through the
    admin Reset on /manage/judges/).

    The two forms share one route; the password branch is recognized by its
    own fields, so these tests also pin that dispatch stays independent.
    """

    def setUp(self):
        self.admin = make_user(username="admin1", password="admin123",
                               role="admin", is_staff=True)
        self.judge = make_user(username="judge1", password="judge123")
        self.client.force_login(self.admin)

    def _post_password(self, current, new1, new2):
        return self.client.post(
            reverse("tabapp:user_settings"),
            {"current_password": current, "new_password1": new1,
             "new_password2": new2},
            follow=True,
        )

    def test_get_page_offers_the_form_to_staff(self):
        resp = self.client.get(reverse("tabapp:user_settings"))
        self.assertContains(resp, 'name="current_password"')
        self.assertContains(resp, 'name="new_password1"')
        self.assertContains(resp, 'name="new_password2"')

    def test_judge_get_page_hides_the_form(self):
        self.client.force_login(self.judge)
        resp = self.client.get(reverse("tabapp:user_settings"))
        self.assertNotIn('name="current_password"', resp.content.decode())
        self.assertNotIn("Update Password", resp.content.decode())

    def test_admin_can_change_their_own_password(self):
        resp = self._post_password("admin123", "brand-new-pass-9", "brand-new-pass-9")
        self.assertContains(resp, "Password updated.")
        self.admin.refresh_from_db()
        self.assertTrue(self.admin.check_password("brand-new-pass-9"))

    def test_judge_post_is_rejected_and_password_untouched(self):
        # Even a hand-crafted POST (form hidden for judges) changes nothing.
        self.client.force_login(self.judge)
        resp = self._post_password("judge123", "judgelife-42", "judgelife-42")
        self.assertContains(resp, "managed by the event admin")
        self.judge.refresh_from_db()
        self.assertTrue(self.judge.check_password("judge123"))
        self.assertFalse(self.judge.check_password("judgelife-42"))

    def test_new_login_works_after_change(self):
        resp = self._post_password("admin123", "rotated-pass-7", "rotated-pass-7")
        self.assertContains(resp, "Password updated.")
        self.client.logout()
        ok = self.client.login(username="admin1", password="rotated-pass-7")
        self.assertTrue(ok)

    def test_wrong_current_password_rejected(self):
        resp = self._post_password("wrong-one", "fresh-pass-3", "fresh-pass-3")
        self.assertContains(resp, "Current password is incorrect.")
        self.admin.refresh_from_db()
        self.assertTrue(self.admin.check_password("admin123"))

    def test_mismatched_confirmation_rejected(self):
        resp = self._post_password("admin123", "fresh-pass-3", "different-pass")
        self.assertContains(resp, "do not match")
        self.admin.refresh_from_db()
        self.assertTrue(self.admin.check_password("admin123"))

    def test_weak_new_password_rejected_by_validators(self):
        # Too short (< 6) → MinimumLengthValidator fires.
        resp = self._post_password("admin123", "abc", "abc")
        self.assertContains(resp, "6 characters")
        self.admin.refresh_from_db()
        self.assertTrue(self.admin.check_password("admin123"))

    def test_all_numeric_new_password_rejected(self):
        resp = self._post_password("admin123", "12345678", "12345678")
        self.assertContains(resp, "entirely numeric")
        self.admin.refresh_from_db()
        self.assertTrue(self.admin.check_password("admin123"))

    def test_theme_post_never_enters_password_branch(self):
        # A preferences-only POST (no password fields) must not trip the
        # password branch, and vice versa: a password POST leaves theme
        # settings untouched.
        resp = self.client.post(
            reverse("tabapp:user_settings"),
            {"theme": "dark", "text_size": "normal"},
            follow=True,
        )
        self.assertContains(resp, "Preferences saved.")
        self.admin.refresh_from_db()
        self.assertEqual(self.admin.theme, "dark")
        self.assertTrue(self.admin.check_password("admin123"))

    def test_password_post_leaves_preferences_untouched(self):
        resp = self._post_password("admin123", "rotated-pass-8", "rotated-pass-8")
        self.assertContains(resp, "Password updated.")
        self.admin.refresh_from_db()
        self.assertEqual(self.admin.theme, User.THEME_GUILD)  # unchanged by password POST

    def test_anonymous_cannot_change_password(self):
        self.client.logout()
        resp = self.client.post(
            reverse("tabapp:user_settings"),
            {"current_password": "admin123", "new_password1": "hijack-pass-1",
             "new_password2": "hijack-pass-1"},
        )
        self.assertEqual(resp.status_code, 302)
        self.assertIn("/login/", resp["Location"])


class ModeToggleTests(TestCase):
    """Navbar quick light/dark toggle (POSTs to /settings/ with toggle_mode)."""

    def setUp(self):
        self.judge = make_user(username="judgeX")
        self.client.force_login(self.judge)

    def _toggle(self, next_url=None):
        data = {"toggle_mode": "1"}
        if next_url is not None:
            data["next"] = next_url
        return self.client.post(reverse("tabapp:user_settings"), data)

    def test_toggle_flips_light_to_dark_and_back(self):
        resp = self._toggle(next_url=reverse("tabapp:score_home"))
        self.judge.refresh_from_db()
        self.assertEqual(self.judge.theme, User.THEME_DARK)
        self.assertEqual(resp.status_code, 302)
        self.assertIn(reverse("tabapp:score_home"), resp["Location"])
        self._toggle()
        self.judge.refresh_from_db()
        self.assertEqual(self.judge.theme, User.THEME_GUILD)

    def test_toggle_flips_within_theme_family(self):
        # Sapphire <-> Sapphire Night: the hue survives the mode switch.
        self.judge.theme = User.THEME_SAPPHIRE
        self.judge.save(update_fields=["theme"])
        self._toggle()
        self.judge.refresh_from_db()
        self.assertEqual(self.judge.theme, User.THEME_SAPPHIRE_NIGHT)
        self._toggle()
        self.judge.refresh_from_db()
        self.assertEqual(self.judge.theme, User.THEME_SAPPHIRE)

    def test_toggle_covers_every_night_family(self):
        pairs = [
            (User.THEME_EMERALD, User.THEME_EMERALD_NIGHT),
            (User.THEME_RUBY, User.THEME_RUBY_NIGHT),
            (User.THEME_ROYAL, User.THEME_ROYAL_NIGHT),
            (User.THEME_GOLD, User.THEME_GOLD_NIGHT),
            (User.THEME_ROSE, User.THEME_ROSE_NIGHT),
            (User.THEME_TEAL, User.THEME_TEAL_NIGHT),
            (User.THEME_MONO, User.THEME_MONO_NIGHT),
        ]
        for light, dark in pairs:
            with self.subTest(theme=light):
                self.judge.theme = light
                self.judge.save(update_fields=["theme"])
                self._toggle()
                self.judge.refresh_from_db()
                self.assertEqual(self.judge.theme, dark)
                self._toggle()
                self.judge.refresh_from_db()
                self.assertEqual(self.judge.theme, light)

    def test_unknown_theme_falls_back_to_midnight_then_guild(self):
        # Hand-edited DB slugs never dead-end the toggle: unknown -> dark,
        # then dark -> guild.
        self.judge.theme = "hand-edited"
        self.judge.save(update_fields=["theme"])
        self._toggle()
        self.judge.refresh_from_db()
        self.assertEqual(self.judge.theme, User.THEME_DARK)
        self._toggle()
        self.judge.refresh_from_db()
        self.assertEqual(self.judge.theme, User.THEME_GUILD)

    def test_midnight_flips_to_guild(self):
        self.judge.theme = User.THEME_DARK
        self.judge.save(update_fields=["theme"])
        self._toggle()
        self.judge.refresh_from_db()
        self.assertEqual(self.judge.theme, User.THEME_GUILD)

    def test_offsite_next_falls_back_to_settings(self):
        for bad in ("//evil.example.com", "https://evil.example.com/x"):
            with self.subTest(next=bad):
                resp = self._toggle(next_url=bad)
                self.assertIn(reverse("tabapp:user_settings"), resp["Location"])

    def test_theme_post_never_enters_toggle_branch(self):
        self.client.post(
            reverse("tabapp:user_settings"),
            {"theme": User.THEME_RUBY, "text_size": User.TEXT_SIZE_NORMAL},
        )
        self.judge.refresh_from_db()
        self.assertEqual(self.judge.theme, User.THEME_RUBY)

    def test_navbar_carries_the_toggle_for_logged_in_users(self):
        resp = self.client.get(reverse("tabapp:score_home"))
        self.assertContains(resp, 'name="toggle_mode"')
        self.assertContains(resp, "mode-toggle")