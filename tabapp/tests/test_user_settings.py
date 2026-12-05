"""Per-user settings page: theme + text-size preferences.

Covers access control, defaults, saving (incl. atomic validation), the
<body> preference classes rendered by the body_classes template tag, and
brand css_vars now reaching the judge-facing score pages.
"""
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
        self.assertEqual(palette["bg"], "#ffffff")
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
        self.assertContains(resp, '<body class="theme-dark textsize-large">')

    def test_default_user_body_has_no_theme_classes(self):
        self.client.force_login(self.judge)
        resp = self.client.get(reverse("tabapp:user_settings"))
        self.assertContains(resp, '<body class="">')

    def test_anonymous_body_has_no_theme_classes(self):
        resp = self.client.get(reverse("tabapp:login"))
        self.assertContains(resp, '<body class="">')


class ThemeCatalogTests(TestCase):
    """The picker offers exactly 10 curated palettes; every one round-trips."""

    def setUp(self):
        self.judge = make_user(username="judge1")
        self.client.force_login(self.judge)

    def test_exactly_ten_themes_offered(self):
        self.assertEqual(len(User.THEME_CHOICES), 10)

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

    def test_guild_theme_stays_classless(self):
        """The default theme matches the :root defaults — no body class."""
        resp = self.client.get(reverse("tabapp:user_settings"))
        self.assertContains(resp, '<body class="">')

    def test_settings_page_renders_a_card_for_every_theme(self):
        resp = self.client.get(reverse("tabapp:user_settings"))
        for slug, _label in User.THEME_CHOICES:
            with self.subTest(theme=slug):
                self.assertContains(resp, f'value="{slug}"')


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