"""Scoring-engine tests: compute_leaderboard is the source of truth for ranking."""
from django.test import TestCase

from tabapp.models import Brand
from tabapp.services import compute_leaderboard, current_brand, serialize_palette

from .helpers import add_score, make_candidate, make_judge, make_round, seed_five_rounds


class ComputeLeaderboardTests(TestCase):
    def test_empty_state_returns_empty_board(self):
        seed_five_rounds()
        self.assertEqual(compute_leaderboard(), [])

    def test_no_rounds_still_lists_candidates_with_zero_total(self):
        make_candidate(number=1, name="Alice")
        board = compute_leaderboard()
        self.assertEqual(len(board), 1)
        self.assertEqual(board[0]["grand_total"], 0.0)
        self.assertEqual(board[0]["rounds"], [])
        self.assertEqual(board[0]["rank"], 1)

    def test_round_average_is_mean_of_judge_inputs(self):
        rnd = make_round(name="Talent", max_score=10)
        cand = make_candidate(number=1, name="Alice")
        for value in (9, 8, 7):  # mean = 8.0
            add_score(rnd, cand, make_judge(email=f"j{value}@event.local"), value)
        board = compute_leaderboard()
        self.assertAlmostEqual(board[0]["rounds"][0]["avg"], 8.0)
        self.assertAlmostEqual(board[0]["grand_total"], 8.0)

    def test_grand_total_sums_all_round_averages(self):
        rounds = seed_five_rounds()
        cand = make_candidate(number=1, name="Alice")
        judge_a = make_judge(name="A", email="a@event.local")
        judge_b = make_judge(name="B", email="b@event.local")
        # Production Number: (9+10)/2 = 9.5 ; Talent: 8/1 = 8 ; rest unscored -> 0
        add_score(rounds[0], cand, judge_a, 9)
        add_score(rounds[0], cand, judge_b, 10)
        add_score(rounds[1], cand, judge_a, 8)
        board = compute_leaderboard()
        self.assertAlmostEqual(board[0]["grand_total"], 17.5)

    def test_ranking_descending_by_grand_total(self):
        rnd = make_round(name="Talent", max_score=10)
        high = make_candidate(number=2, name="High")
        low = make_candidate(number=1, name="Low")
        judge = make_judge()
        add_score(rnd, high, judge, 9)
        add_score(rnd, low, judge, 5)
        board = compute_leaderboard()
        self.assertEqual([r["name"] for r in board], ["High", "Low"])
        self.assertEqual([r["rank"] for r in board], [1, 2])

    def test_tie_break_is_candidate_number_ascending(self):
        rnd = make_round(name="Talent", max_score=10)
        judge = make_judge()
        c9 = make_candidate(number=9, name="Nine")
        c3 = make_candidate(number=3, name="Three")
        add_score(rnd, c9, judge, 8)
        add_score(rnd, c3, judge, 8)
        board = compute_leaderboard()
        self.assertEqual([r["name"] for r in board], ["Three", "Nine"])
        self.assertEqual(board[0]["rank"], 1)

    def test_inactive_candidates_excluded(self):
        rnd = make_round(name="Talent")
        active = make_candidate(number=1, name="Active")
        inactive = make_candidate(number=2, name="Inactive", active=False)
        judge = make_judge()
        add_score(rnd, inactive, judge, 10)  # top score; must not appear
        board = compute_leaderboard()
        self.assertEqual([r["name"] for r in board], ["Active"])

    def test_round_details_carry_name_avg_and_max(self):
        rnd = make_round(name="Interview", max_score=30, order=1)
        cand = make_candidate()
        add_score(rnd, cand, make_judge(), 25)
        detail = compute_leaderboard()[0]["rounds"][0]
        self.assertEqual(detail["round"], "Interview")
        self.assertEqual(detail["max"], 30)
        self.assertAlmostEqual(detail["avg"], 25.0)

    def test_rounds_listed_in_order_field(self):
        make_round(name="Second", order=2)
        make_round(name="First", order=1)
        cand = make_candidate()
        board = compute_leaderboard()
        names = [r["round"] for r in board[0]["rounds"]]
        self.assertEqual(names, ["First", "Second"])


class BestHighlightTests(TestCase):
    """Per-category 'best' flags drive the live-board highlight."""

    def test_best_flagged_per_round_column_and_total(self):
        r1 = make_round(name="Talent", order=1)
        r2 = make_round(name="Interview", order=2)
        judge = make_judge()
        alice = make_candidate(number=1, name="Alice")
        bea = make_candidate(number=2, name="Bea")
        add_score(r1, alice, judge, 9)
        add_score(r1, bea, judge, 7)
        add_score(r2, alice, judge, 8)
        add_score(r2, bea, judge, 6)
        board = {r["name"]: r for r in compute_leaderboard()}
        # Alice sweeps both columns and the total; Bea takes neither.
        self.assertEqual(board["Alice"]["best_rounds"], [True, True])
        self.assertEqual(board["Bea"]["best_rounds"], [False, False])
        self.assertTrue(board["Alice"]["best_total"])
        self.assertFalse(board["Bea"]["best_total"])

    def test_ties_highlight_every_tied_candidate(self):
        rnd = make_round(name="Talent")
        judge = make_judge()
        a = make_candidate(number=1, name="A")
        b = make_candidate(number=2, name="B")
        add_score(rnd, a, judge, 8)
        add_score(rnd, b, judge, 8)
        board = {r["name"]: r for r in compute_leaderboard()}
        self.assertEqual(board["A"]["best_rounds"], [True])
        self.assertEqual(board["B"]["best_rounds"], [True])
        self.assertTrue(board["A"]["best_total"])
        self.assertTrue(board["B"]["best_total"])

    def test_unscored_board_has_no_highlights(self):
        """Nobody has scored yet -> every flag stays False (no all-gold board)."""
        make_round(name="Talent")
        make_candidate(number=1, name="Alice")
        make_candidate(number=2, name="Bea")
        for row in compute_leaderboard():
            self.assertEqual(row["best_rounds"], [False])
            self.assertFalse(row["best_total"])

    def test_unscored_candidate_never_flagged_in_scored_column(self):
        rnd = make_round(name="Talent")
        judge = make_judge()
        scored = make_candidate(number=1, name="Scored")
        unscored = make_candidate(number=2, name="Unscored")
        add_score(rnd, scored, judge, 5)
        board = {r["name"]: r for r in compute_leaderboard()}
        self.assertEqual(board["Scored"]["best_rounds"], [True])
        self.assertEqual(board["Unscored"]["best_rounds"], [False])

    def test_flags_present_even_without_rounds(self):
        make_candidate(number=1, name="Alice")
        row = compute_leaderboard()[0]
        self.assertEqual(row["best_rounds"], [])
        self.assertFalse(row["best_total"])


class BrandUtilTests(TestCase):
    def test_current_brand_is_pk1_singleton(self):
        b1 = current_brand()
        b2 = current_brand()
        self.assertEqual(b1.pk, 1)
        self.assertEqual(b1.pk, b2.pk)

    def test_serialize_palette_builds_css_var_string(self):
        css = serialize_palette({"primary": "#1f6feb", "accent": "#f97316"})
        self.assertIn("--primary:#1f6feb", css)
        self.assertIn("--accent:#f97316", css)

    def test_serialize_palette_empty(self):
        self.assertEqual(serialize_palette({}), "")

    def test_serialize_palette_poisoned_falls_back_to_defaults(self):
        # Regression (#7): a non-dict palette (Django admin JSON, DB surgery)
        # used to AttributeError on .items() — the context processor renders on
        # every page, so one bad save 500'd the whole instance.
        from tabapp.models import _default_brand_palette

        expected = " ".join(f"--{k}:{v}" for k, v in _default_brand_palette().items())
        for poisoned in ("oops", [1, 2], None, 5):
            with self.subTest(palette=poisoned):
                self.assertEqual(serialize_palette(poisoned), expected)

    def test_serialize_palette_skips_entries_that_could_break_css(self):
        # Keys/values are inlined into <style> via |safe: anything that could
        # escape the custom-property declaration is dropped, not rendered.
        palette = {
            "accent": "#f97316",                    # clean entry survives
            "evil": "red; } body { display:none",   # breakout characters
            "bad key": "blue",                      # key with a space
            "count": 5,                             # non-string value
        }
        self.assertEqual(serialize_palette(palette), "--accent:#f97316")

    def test_serialize_palette_all_entries_unusable_is_empty(self):
        # Empty result -> "" (no inline block; style.css :root defaults apply).
        self.assertEqual(serialize_palette({"bad key": "red"}), "")


class RoundActiveTests(TestCase):
    def test_round_active_mirrors_not_finalized(self):
        from tabapp.services import round_active

        rnd = make_round()
        self.assertTrue(round_active(rnd))
        rnd.finalized = True
        self.assertFalse(round_active(rnd))