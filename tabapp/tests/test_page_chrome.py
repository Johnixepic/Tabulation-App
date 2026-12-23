"""Page-chrome consistency guards.

Covers the post-event polish batch:
- every render gets `brand` + `css_vars` via the context processor, so the
  event name and palette can't be forgotten on a screen (the admin
  screens used to fall back to "Pageant Tabulation");
- /results/ carries the sidebar nav (staff menu; Scoreboard-only anonymous);
- My Settings highlights itself as the active sidebar link;
- Icon Rail + Dock chrome: the masthead carries brand, nav and the user footer;
  pages with actions get a page-actions row; ≤900px the nav becomes a bottom
  dock and the strip burger opens the all-pages sheet.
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

    ACTIVE_RE = re.compile(r'class="sidebar-link active">\s*<span class="icon" aria-hidden="true">&#xE3B7;</span>')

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

    def test_mobile_dock_css(self):
        # Icon Rail + Dock: the strip's event name can shrink/ellipse, the
        # nav is a bottom dock, and body.nav-open turns it into the sheet.
        self.assertIn("body.nav-open .sidebar-nav", self.css)
        self.assertIn("text-overflow: ellipsis", self.css)
        self.assertIn(".btn.btn-sm", self.css)


class RailDockChromeTests(TestCase):
    """Icon Rail + Dock markup guards."""

    def setUp(self):
        self.brand, _ = Brand.objects.get_or_create(pk=1)
        self.admin = make_user(username="admin", role="admin", is_staff=True)

    def test_masthead_carries_brand_nav_and_user_footer(self):
        self.client.force_login(self.admin)
        body = self.client.get(reverse("tabapp:admin_dashboard")).content.decode()
        self.assertIn('class="masthead', body)
        self.assertIn("masthead-brand", body)
        self.assertIn("masthead-foot", body)
        # The mobile strip + burger + sheet close button exist in every render;
        # CSS hides them on desktop and shows them ≤900px.
        self.assertIn('id="nav-burger"', body)
        self.assertIn("mobile-strip", body)
        self.assertIn('id="masthead-nav"', body)
        self.assertIn('id="nav-sheet-close"', body)
        # The old top navbar / left rail are gone.
        self.assertNotIn('class="navbar"', body)
        self.assertNotIn('class="sidebar"', body)

    def test_page_actions_live_in_the_content_column(self):
        self.client.force_login(self.admin)
        body = self.client.get(reverse("tabapp:admin_dashboard")).content.decode()
        self.assertIn("page-actions", body)
        self.assertIn("Logout", body)

    def test_nav_script_is_loaded(self):
        self.client.force_login(self.admin)
        body = self.client.get(reverse("tabapp:score_home")).content.decode()
        self.assertIn("tabapp/js/nav.js", body)


class PrintFormatTests(SimpleTestCase):
    """The printed results sheet must be clean on paper from ANY theme."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        css_path = join(dirname(dirname(__file__)), "static", "tabapp", "css", "style.css")
        with open(css_path, encoding="utf-8") as fh:
            cls.full_css = fh.read()
        cls.print_css = cls.full_css.split("@media print")[-1]

    def test_page_margins_set(self):
        self.assertIn("@page { margin:", self.full_css)

    def test_palette_reset_beats_theme_classes(self):
        # body[class*="theme-"] matches body.theme-dark (0,1,1); without it
        # Midnight's light --text prints as faint gray on white paper.
        self.assertRegex(self.print_css, r"body,\s*body\[class\*=\"theme-\"\]")
        self.assertIn("--text: #111827", self.print_css)

    def test_table_headers_repeat_across_pages(self):
        self.assertIn("thead { display: table-header-group; }", self.print_css)

    def test_best_cell_highlight_survives_print(self):
        # Inset box-shadows don't print; the ring must be an outline/border.
        self.assertIn("td.best { box-shadow: none;", self.print_css)

    def test_chrome_and_controls_stripped(self):
        for selector in (".masthead", ".mobile-strip", ".no-print"):
            self.assertIn(selector, self.print_css)
