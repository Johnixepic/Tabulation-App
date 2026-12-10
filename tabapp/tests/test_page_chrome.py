"""Page-chrome consistency guards.

Covers the post-event polish batch:
- every render gets `brand` + `css_vars` via the context processor, so the
  navbar event name and palette can't be forgotten on a screen (the admin
  screens used to fall back to "Pageant Tabulation");
- /results/ carries the sidebar nav (staff menu; Scoreboard-only anonymous);
- My Settings highlights itself as the active sidebar link;
- buttons never underline on hover and every variant has a subtle hover;
- the mobile navbar grid lets the title shrink so actions can't overlap it.
"""
import re
from os.path import join, dirname

from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from tabapp.models import Brand

from .helpers import make_user


class BrandContextTests(TestCase):
    """Views that never pass `brand` still render the event name + palette."""

    def setUp(self):
        self.brand, _ = Brand.objects.get_or_create(pk=1)
        self.brand.pageant_name = "Miss Totolan 2026"
        self.brand.save()

    def test_admin_screens_show_event_name_and_palette(self):
        admin = make_user(username="admin", role="admin", is_staff=True)
        self.client.force_login(admin)
        urls = [
            reverse("tabapp:admin_dashboard"),
            reverse("tabapp:admin_judges"),
            reverse("tabapp:admin_rounds"),
            reverse("tabapp:admin_candidates"),
            reverse("tabapp:admin_progress"),
            reverse("tabapp:admin_activity"),
        ]
        for url in urls:
            body = self.client.get(url).content.decode()
            self.assertIn("Miss Totolan 2026", body, url)
            self.assertIn("--accent:", body, url)


class ResultsSidebarTests(TestCase):
    """/results/ used to render with an empty sidebar (only My Settings)."""

    def setUp(self):
        self.brand, _ = Brand.objects.get_or_create(pk=1)
        self.brand.save()

    def test_staff_get_the_full_sidebar(self):
        admin = make_user(username="admin", role="admin", is_staff=True)
        self.client.force_login(admin)
        body = self.client.get(reverse("tabapp:final_results")).content.decode()
        self.assertIn(">Scoreboard</span>", body)
        self.assertIn(">Dashboard</span>", body)
        self.assertIn(">Event Settings</span>", body)

    def test_anonymous_big_screen_gets_scoreboard_only(self):
        self.brand.board_public = True
        self.brand.save()
        body = self.client.get(reverse("tabapp:final_results")).content.decode()
        self.assertIn(">Scoreboard</span>", body)
        self.assertNotIn(">Dashboard</span>", body)


class SettingsActiveLinkTests(TestCase):
    """The My Settings link must light up while the settings page is open."""

    ACTIVE_RE = re.compile(r'class="sidebar-link active">\s*<span>🎨</span>')

    def test_active_on_settings_page(self):
        judge = make_user()
        self.client.force_login(judge)
        body = self.client.get(reverse("tabapp:user_settings")).content.decode()
        self.assertRegex(body, self.ACTIVE_RE)

    def test_not_active_on_other_pages(self):
        judge = make_user()
        self.client.force_login(judge)
        body = self.client.get(reverse("tabapp:score_home")).content.decode()
        self.assertNotRegex(body, self.ACTIVE_RE)


class ChromeCssTests(SimpleTestCase):
    """Static guards on style.css for the hover language + mobile navbar."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        css_path = join(dirname(dirname(__file__)), "static", "tabapp", "css", "style.css")
        with open(css_path, encoding="utf-8") as fh:
            cls.css = fh.read()

    def test_buttons_never_underline_on_hover(self):
        self.assertIn(".btn:hover:not(:disabled) { text-decoration: none;", self.css)

    def test_every_button_variant_has_a_hover_treatment(self):
        for variant in (".btn-primary", ".btn-accent", ".btn-ghost", ".btn-danger"):
            self.assertRegex(self.css, re.escape(variant) + r":hover")

    def test_mobile_navbar_title_can_shrink(self):
        # Shrinkable middle slot: actions can't overflow back over the title.
        self.assertIn("auto minmax(0, 1fr) auto", self.css)
