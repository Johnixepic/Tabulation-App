"""Printable final results page (/results/)."""
from django.test import Client, TestCase
from django.urls import reverse

from tabapp.models import Brand

from .helpers import add_score, make_candidate, make_judge, make_round, make_user


def staff_client(username="boss"):
    user = make_user(username=username, role="admin", is_staff=True)
    client = Client()
    client.force_login(user)
    return client


class FinalResultsTests(TestCase):
    def setUp(self):
        self.brand = Brand.objects.get_or_create(pk=1)[0]

    def _make_scores(self):
        rnd = make_round(max_score=10)
        judge = make_judge(name="J1")
        add_score(rnd, make_candidate(number=1, name="Low"), judge, 4)
        add_score(rnd, make_candidate(number=2, name="Top"), judge, 9)

    def test_anonymous_blocked_when_board_private(self):
        self.brand.board_public = False
        self.brand.save()
        resp = Client().get(reverse("tabapp:final_results"))
        # Not following the redirect: /login/ chain aside, we only care it bounces.
        self.assertEqual(resp.status_code, 302)
        self.assertIn(reverse("tabapp:login"), resp["Location"])

    def test_anonymous_allowed_when_board_public(self):
        self.brand.board_public = True
        self.brand.save()
        self._make_scores()
        resp = Client().get(reverse("tabapp:final_results"))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Final Results")
        self.assertContains(resp, "Top")

    def test_staff_always_allowed(self):
        self.brand.board_public = False
        self.brand.save()
        self._make_scores()
        resp = staff_client().get(reverse("tabapp:final_results"))
        self.assertEqual(resp.status_code, 200)

    def test_leaderboard_ranked_in_context(self):
        self._make_scores()
        resp = staff_client().get(reverse("tabapp:final_results"))
        board = resp.context["leaderboard"]
        self.assertEqual([r["name"] for r in board], ["Top", "Low"])
        self.assertEqual(board[0]["rank"], 1)

    def test_empty_state(self):
        resp = staff_client().get(reverse("tabapp:final_results"))
        self.assertContains(resp, "No scores recorded yet")

    def test_zero_round_event_shows_empty_state_not_fabricated_ranking(self):
        # F4: candidates exist but no rounds are configured yet.
        make_candidate(number=1, name="Alice")
        resp = staff_client().get(reverse("tabapp:final_results"))
        self.assertContains(resp, "No scores recorded yet")
        self.assertEqual(resp.context["leaderboard"], [])

    def test_event_name_printed_on_results(self):
        """The admin-set event name must appear on the printable sheet."""
        self.brand.pageant_name = "Miss Totolan 2026"
        self.brand.save()
        self._make_scores()
        resp = staff_client().get(reverse("tabapp:final_results"))
        self.assertContains(resp, "Miss Totolan 2026")

    def test_event_name_printed_even_without_scores(self):
        """Header (event name) renders even in the empty state."""
        self.brand.pageant_name = "Miss Bayan ng Tabulan 2027"
        self.brand.save()
        resp = staff_client().get(reverse("tabapp:final_results"))
        self.assertContains(resp, "Miss Bayan ng Tabulan 2027")

    def test_print_header_has_club_and_school_logos(self):
        """The printed sheet carries the club + school logos (print-only)."""
        resp = staff_client().get(reverse("tabapp:final_results"))
        self.assertContains(resp, "print-header")
        self.assertContains(resp, "/media/brand/print/programmers-guild.jpg")
        self.assertContains(resp, "/media/brand/print/cristal-e-college.png")

    def test_no_template_comment_leaks_into_output(self):
        """Regression: a multi-line {# #} comment rendered literally on the page."""
        resp = staff_client().get(reverse("tabapp:final_results"))
        self.assertNotIn("{#", resp.content.decode())


class ResultsRankTintTests(TestCase):
    """/results/ renders the same medal-row tints and best-cell flags as the board.

    Rank 1 -> .leader, rank 2 -> .podium-2, rank 3 -> .podium-3 (shared CSS with
    /board/, which assigns the classes client-side); each category's top scorer
    and the overall leader get class="best" via the flagged_rounds filter.
    """

    def setUp(self):
        Brand.objects.get_or_create(pk=1)[0]
        rnd = make_round(max_score=10)
        judge = make_judge(name="J1")
        self.top = make_candidate(number=1, name="Top")
        self.mid = make_candidate(number=2, name="Mid")
        self.low = make_candidate(number=3, name="Low")
        add_score(rnd, self.top, judge, 9)
        add_score(rnd, self.mid, judge, 6)
        add_score(rnd, self.low, judge, 3)

    def test_rows_carry_per_rank_tint_classes(self):
        resp = staff_client().get(reverse("tabapp:final_results"))
        html = resp.content.decode()
        self.assertIn('<tr class="leader">', html)
        self.assertIn('<tr class="podium-2">', html)
        self.assertIn('<tr class="podium-3">', html)

    def test_best_cells_flagged_only_for_the_leader(self):
        resp = staff_client().get(reverse("tabapp:final_results"))
        html = resp.content.decode()
        # Top (9): best round cell + best total cell -> exactly two flagged tds.
        self.assertEqual(html.count('class="best"'), 2)
        self.assertIn('<td class="best">9.00</td>', html)
        self.assertIn('<td class="best"><strong>9.00</strong></td>', html)
        # Mid and Low stay plain: no best markup around their averages.
        self.assertIn("<td>6.00</td>", html)
        self.assertIn("<td>3.00</td>", html)

    def test_flagged_rounds_filter_pairs_lengths(self):
        from tabapp.templatetags.tabapp_tags import flagged_rounds

        rounds = [{"avg": 9}, {"avg": 6}]
        pairs = list(flagged_rounds(rounds, [True, False]))
        self.assertEqual(pairs, [(rounds[0], True), (rounds[1], False)])
        # Mismatched lengths: zip stops at the shorter side, no crash.
        self.assertEqual(len(list(flagged_rounds(rounds, [True]))), 1)


class TemplateCommentHygieneTests(TestCase):
    """Django's inline-comment regex has no DOTALL: {# ... #} must stay on one line.

    A multi-line comment is NOT parsed; it renders verbatim into the HTML.
    """

    def test_no_multiline_inline_comments_in_templates(self):
        import glob
        from os.path import join, dirname

        tpl_dir = join(dirname(dirname(__file__)), "templates")
        offenders = []
        for path in sorted(glob.glob(join(tpl_dir, "**", "*.html"), recursive=True)):
            with open(path, encoding="utf-8") as fh:
                for lineno, line in enumerate(fh, start=1):
                    if line.count("{#") > line.count("#}"):
                        offenders.append(f"{path}:{lineno}")
        self.assertEqual(offenders, [], f"multi-line {{# #}} comments render literally: {offenders}")


class ResponsiveLayoutTests(TestCase):
    """Phone/tablet/desktop support: every table ships in a horizontal scroller
    and the viewport meta allows pinch-zoom (accessibility)."""

    def test_every_template_table_is_wrapped_in_a_scroller(self):
        import glob
        from os.path import join, dirname

        tpl_dir = join(dirname(dirname(__file__)), "templates")
        offenders = []
        for path in sorted(glob.glob(join(tpl_dir, "**", "*.html"), recursive=True)):
            with open(path, encoding="utf-8") as fh:
                html = fh.read()
            tables = html.count("<table")
            wraps = html.count('<div class="table-wrap">')
            if tables != wraps:
                offenders.append(f"{path} ({tables} tables, {wraps} wraps)")
        self.assertEqual(offenders, [], f"tables without .table-wrap scroller: {offenders}")

    def test_viewport_allows_pinch_zoom(self):
        from os.path import join, dirname

        with open(
            join(dirname(dirname(__file__)), "templates", "base.html"), encoding="utf-8"
        ) as fh:
            head = fh.read()
        self.assertNotIn("user-scalable=no", head)
        self.assertNotIn("maximum-scale", head)

    def test_rendered_pages_carry_table_wrappers(self):
        from tabapp.models import Round

        Round.objects.create(name="Prelims", max_score=10, order=1)
        resp = staff_client().get(reverse("tabapp:board"))
        self.assertContains(resp, "table-wrap")