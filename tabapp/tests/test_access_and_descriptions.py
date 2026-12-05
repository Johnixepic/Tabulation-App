"""Standings access rules + admin-editable round descriptions.

Two policies locked down here:
1. Judges never see standings — no links in the judge UI, and the URLs
   (/board/, /results/, /board/data/) are blocked server-side even when
   `Brand.board_public` is on (that flag is for anonymous big screens).
2. Admins can attach a description to each round; judges see it on both
   score-entry screens.
"""
from django.test import Client, TestCase
from django.urls import reverse

from tabapp.models import Brand, Round

from .helpers import make_round, make_user


def logged_in(user):
    client = Client()
    client.force_login(user)
    return client


class JudgeStandingsAccessTests(TestCase):
    def setUp(self):
        self.brand = Brand.objects.get_or_create(pk=1)[0]
        # Public flag ON — the strictest case: judges must still be walled off.
        self.brand.board_public = True
        self.brand.save()
        self.judge = make_user(username="judgey", role="judge")
        self.staff = make_user(username="boss", role="admin", is_staff=True)
        self.rnd = make_round(name="Talent", max_score=10)

    # --- URL-level enforcement -------------------------------------------

    def test_judge_blocked_from_board_even_when_public(self):
        resp = logged_in(self.judge).get(reverse("tabapp:board"))
        self.assertRedirects(resp, reverse("tabapp:score_home"),
                             fetch_redirect_response=False)

    def test_judge_blocked_from_results_even_when_public(self):
        resp = logged_in(self.judge).get(reverse("tabapp:final_results"))
        self.assertRedirects(resp, reverse("tabapp:score_home"),
                             fetch_redirect_response=False)

    def test_judge_blocked_from_board_data_feed(self):
        resp = logged_in(self.judge).get(reverse("tabapp:board_data"))
        self.assertEqual(resp.status_code, 403)

    def test_anonymous_big_screen_still_works_when_public(self):
        # The public flag exists for unauthenticated event-night screens.
        self.assertEqual(Client().get(reverse("tabapp:board")).status_code, 200)
        self.assertEqual(Client().get(reverse("tabapp:final_results")).status_code, 200)

    def test_staff_access_board_even_when_private(self):
        self.brand.board_public = False
        self.brand.save()
        self.assertEqual(logged_in(self.staff).get(reverse("tabapp:board")).status_code, 200)

    # --- UI-level enforcement ---------------------------------------------

    def _no_standings_links(self, user, url):
        resp = logged_in(user).get(url)
        self.assertNotContains(resp, 'href="/board/"')
        self.assertNotContains(resp, 'href="/results/"')

    def test_judge_score_pages_have_no_standings_links(self):
        self._no_standings_links(self.judge, reverse("tabapp:score_home"))
        self._no_standings_links(self.judge, reverse("tabapp:score_round", args=[self.rnd.pk]))

    def test_judge_settings_page_has_no_standings_link(self):
        self._no_standings_links(self.judge, reverse("tabapp:user_settings"))

    def test_staff_settings_page_keeps_scoreboard_link(self):
        resp = logged_in(self.staff).get(reverse("tabapp:user_settings"))
        self.assertContains(resp, 'href="/board/"')

    def test_board_page_no_longer_links_judge_dashboard_for_staff(self):
        # The old "Score Entry" sidebar link on /board/ was how admins ended
        # up looking at the judge dashboard; staff now get the Dashboard link.
        resp = logged_in(self.staff).get(reverse("tabapp:board"))
        self.assertNotContains(resp, 'href="/score/home/"')
        self.assertContains(resp, reverse("tabapp:admin_dashboard"))

    def test_staff_gets_full_admin_nav_on_every_page(self):
        # Every staff page carries the complete admin menu — missing links were
        # reported twice ("missing sidebar menus" on /board/ + My Settings, then
        # Activity missing on Progress). Guard all staff pages.
        urls = (
            reverse("tabapp:board"),
            reverse("tabapp:user_settings"),
            reverse("tabapp:admin_dashboard"),
            reverse("tabapp:admin_judges"),
            reverse("tabapp:admin_rounds"),
            reverse("tabapp:admin_candidates"),
            reverse("tabapp:admin_progress"),
            reverse("tabapp:admin_activity"),
            reverse("tabapp:admin_settings"),
        )
        for url in urls:
            resp = logged_in(self.staff).get(url)
            for name in ("admin_dashboard", "admin_judges", "admin_rounds",
                         "admin_candidates", "admin_progress", "admin_activity",
                         "admin_settings"):
                self.assertContains(resp, reverse(f"tabapp:{name}"), msg_prefix=url)

    def test_judge_settings_page_hides_admin_nav(self):
        resp = logged_in(self.judge).get(reverse("tabapp:user_settings"))
        for name in ("admin_dashboard", "admin_rounds", "admin_candidates"):
            self.assertNotContains(resp, reverse(f"tabapp:{name}"), msg_prefix="judge")

    def test_index_routes_staff_flag_over_role(self):
        # A user carrying both the staff flag and the judge role still lands
        # on the admin board (staff wins).
        dual = make_user(username="dual", role="judge", is_staff=True)
        resp = logged_in(dual).get(reverse("tabapp:index"))
        self.assertRedirects(resp, reverse("tabapp:board"), fetch_redirect_response=False)


class RoundDescriptionTests(TestCase):
    def setUp(self):
        self.staff = make_user(username="boss", role="admin", is_staff=True)
        self.judge = make_user(username="judgey", role="judge")

    def test_admin_creates_round_with_description(self):
        url = reverse("tabapp:admin_rounds")
        resp = logged_in(self.staff).post(url, {
            "name": "Interview", "max_score": 30, "order": 2,
            "description": 'Judge wit & poise.\n"Charisma counts."',
        })
        self.assertRedirects(resp, url)
        rnd = Round.objects.get(name="Interview")
        self.assertEqual(rnd.description, 'Judge wit & poise.\n"Charisma counts."')

    def test_admin_updates_existing_description(self):
        rnd = make_round(name="Talent", description="old")
        resp = logged_in(self.staff).post(reverse("tabapp:admin_rounds"), {
            "id": rnd.pk, "name": rnd.name, "max_score": rnd.max_score,
            "order": rnd.order, "description": "new guidance",
        })
        self.assertRedirects(resp, reverse("tabapp:admin_rounds"))
        rnd.refresh_from_db()
        self.assertEqual(rnd.description, "new guidance")

    def test_description_rendered_on_judge_score_round_page(self):
        make_round(name="Swimsuit", description="Poise and confidence on stage.")
        resp = logged_in(self.judge).get(
            reverse("tabapp:score_round", args=[Round.objects.get(name="Swimsuit").pk])
        )
        self.assertContains(resp, "Poise and confidence on stage.")

    def test_description_rendered_on_judge_score_home_card(self):
        make_round(name="Talent", description="Energy and stage presence.")
        resp = logged_in(self.judge).get(reverse("tabapp:score_home"))
        self.assertContains(resp, "Energy and stage presence.")

    def test_admin_rounds_context_carries_descriptions_for_modal(self):
        make_round(name="Interview", description="Line: <b>bold</b> & quotes \"safe\"")
        resp = logged_in(self.staff).get(reverse("tabapp:admin_rounds"))
        payload = resp.context["rounds_json"]
        rid = str(Round.objects.get(name="Interview").pk)
        self.assertEqual(payload[rid]["description"], "Line: <b>bold</b> & quotes \"safe\"")
        # The modal textarea exists for both add and edit flows.
        self.assertContains(resp, 'id="round-desc"')

    def test_description_optional(self):
        rnd = Round.objects.create(name="No Desc", max_score=5, order=9)
        self.assertEqual(rnd.description, "")
