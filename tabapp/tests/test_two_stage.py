"""Two-stage competition: Stage 1 selects the cast, Stage 2 decides the winner.

The mode is opt-in via ``Brand.two_stage_enabled`` (off by default, since most
events run a single stage), so every two-stage test class enables it in setUp.

Covers the split scoring engine (compute_leaderboard is prelims-only;
compute_finalist_board applies carryover), the admin's Advance Finalists
action, finals-scoring restrictions on both HTTP surfaces, the reset parity
that clears the cast along with the scores, plus ``SingleStageModeTests",
which pins the single-stage behavior when the toggle is off.
"""
import json
from unittest import mock

from django.test import TestCase
from django.urls import reverse

from tabapp.models import Brand, Candidate, Round
from tabapp.services import compute_finalist_board, compute_leaderboard, current_brand

from .helpers import add_score, make_candidate, make_judge, make_round, make_user


def post_json(client, url, payload):
    return client.post(url, data=json.dumps(payload), content_type="application/json")


class StageSplitEngineTests(TestCase):
    """compute_leaderboard only ever sees Stage 1 rounds."""

    def setUp(self):
        brand = current_brand()
        brand.two_stage_enabled = True
        brand.save()
        self.prelim = make_round(name="Talent", max_score=10, order=1, stage=Round.STAGE_PRELIM)
        self.final = make_round(name="Coronation", max_score=25, order=2, stage=Round.STAGE_FINAL)
        self.cand = make_candidate(number=1, name="Alice")
        self.judge = make_judge()

    def test_finals_scores_do_not_touch_the_prelim_board(self):
        add_score(self.prelim, self.cand, self.judge, 8)
        add_score(self.final, self.cand, self.judge, 20)
        board = compute_leaderboard()
        self.assertEqual([r["round"] for r in board[0]["rounds"]], ["Talent"])
        self.assertAlmostEqual(board[0]["grand_total"], 8.0)

    def test_prelim_board_badges_finalists(self):
        Candidate.objects.update(is_finalist=True)
        self.assertTrue(compute_leaderboard()[0]["is_finalist"])


class FinalistBoardEngineTests(TestCase):
    """compute_finalist_board: finalists only, carryover applied, ranked."""

    def setUp(self):
        self.brand = current_brand()
        self.brand.two_stage_enabled = True
        self.brand.save()
        self.p1 = make_round(name="Talent", max_score=10, order=1, stage=Round.STAGE_PRELIM)
        self.p2 = make_round(name="Interview", max_score=30, order=2, stage=Round.STAGE_PRELIM)
        self.f1 = make_round(name="Evening Gown", max_score=25, order=3, stage=Round.STAGE_FINAL)
        self.judge = make_judge()

    def test_empty_until_finalists_exist(self):
        self.assertEqual(compute_finalist_board(), [])

    def test_only_finalists_appear_even_with_scores(self):
        a = make_candidate(number=1, name="Alice")
        b = make_candidate(number=2, name="Bea")
        Candidate.objects.filter(pk=a.pk).update(is_finalist=True)
        add_score(self.f1, a, self.judge, 20)
        add_score(self.f1, b, self.judge, 25)  # higher score but NOT a finalist
        board = compute_finalist_board()
        self.assertEqual([r["name"] for r in board], ["Alice"])

    def test_inactive_finalists_excluded(self):
        a = make_candidate(number=1, name="Alice")
        Candidate.objects.filter(pk=a.pk).update(is_finalist=True, active=False)
        add_score(self.f1, a, self.judge, 20)
        self.assertEqual(compute_finalist_board(), [])

    def test_zero_carryover_is_a_clean_slate(self):
        self.brand.carryover_percent = 0
        self.brand.save()
        a = make_candidate(number=1, name="Alice")
        Candidate.objects.filter(pk=a.pk).update(is_finalist=True)
        add_score(self.p1, a, self.judge, 9)   # prelim points must NOT leak in
        add_score(self.f1, a, self.judge, 20)
        row = compute_finalist_board()[0]
        self.assertAlmostEqual(row["carryover"], 0.0)
        self.assertAlmostEqual(row["grand_total"], 20.0)

    def test_carryover_is_percent_of_prelim_total(self):
        self.brand.carryover_percent = 10
        self.brand.save()
        a = make_candidate(number=1, name="Alice")
        Candidate.objects.filter(pk=a.pk).update(is_finalist=True)
        # Prelim total = 9 + 25 = 34 -> carryover = 3.4 ; finals avg = 20.
        add_score(self.p1, a, self.judge, 9)
        add_score(self.p2, a, self.judge, 25)
        add_score(self.f1, a, self.judge, 20)
        row = compute_finalist_board()[0]
        self.assertAlmostEqual(row["carryover"], 3.4)
        self.assertAlmostEqual(row["grand_total"], 23.4)

    def test_ranking_and_tie_break(self):
        self.brand.carryover_percent = 0
        self.brand.save()
        a = make_candidate(number=2, name="Bea")
        b = make_candidate(number=1, name="Alice")
        Candidate.objects.filter(pk__in=[a.pk, b.pk]).update(is_finalist=True)
        add_score(self.f1, a, self.judge, 20)
        add_score(self.f1, b, self.judge, 20)  # tie -> lower number wins
        board = compute_finalist_board()
        self.assertEqual([r["name"] for r in board], ["Alice", "Bea"])
        self.assertEqual([r["rank"] for r in board], [1, 2])


class AdvanceFinalistsViewTests(TestCase):
    """The admin 'Advance Finalists' button picks the top N by prelim total."""

    def setUp(self):
        self.admin = make_user(username="admin", role="admin", is_staff=True)
        self.judge_user = make_user(username="judge1")
        make_judge(name="Judge One", user=self.judge_user)
        self.brand = current_brand()
        self.brand.two_stage_enabled = True
        self.brand.save()
        rnd = make_round(name="Talent", max_score=10, order=1)
        judge = make_judge(email="w@event.local")
        self.low = make_candidate(number=1, name="Low")
        self.mid = make_candidate(number=2, name="Mid")
        self.high = make_candidate(number=3, name="High")
        add_score(rnd, self.low, judge, 4)
        add_score(rnd, self.mid, judge, 7)
        add_score(rnd, self.high, judge, 9)
        self.client.force_login(self.admin)
        # The view now broadcasts the fresh cast; keep real debounce timers out
        # of the suite (convention: patch the views seam).
        patcher = mock.patch("tabapp.views.schedule_broadcast")
        self.broadcast = patcher.start()
        self.addCleanup(patcher.stop)

    def _advance(self):
        return self.client.post(
            reverse("tabapp:advance_finalists"), follow=True
        )

    def test_top_three_advance_by_default(self):
        resp = self._advance()
        self.assertEqual(resp.status_code, 200)
        finalists = set(Candidate.objects.filter(is_finalist=True).values_list("name", flat=True))
        self.assertEqual(finalists, {"High", "Mid", "Low"})

    def test_advance_broadcasts_fresh_cast(self):
        """The announced cast reaches live boards immediately, not just via poll."""
        self._advance()
        self.assertTrue(self.broadcast.called)
        rows = self.broadcast.call_args[0][0]
        flagged = {r["name"] for r in rows if r["is_finalist"]}
        self.assertEqual(flagged, {"High", "Mid", "Low"})

    def test_finalist_count_respected(self):
        self.brand.finalist_count = 1
        self.brand.save()
        self._advance()
        finalists = list(Candidate.objects.filter(is_finalist=True).values_list("name", flat=True))
        self.assertEqual(finalists, ["High"])

    def test_rerunnable_until_stage2_scoring_starts(self):
        self.brand.finalist_count = 1
        self.brand.save()
        self._advance()
        # Raise the cast size and advance again; still allowed pre-finals.
        self.brand.finalist_count = 2
        self.brand.save()
        self._advance()
        finalists = set(Candidate.objects.filter(is_finalist=True).values_list("name", flat=True))
        self.assertEqual(finalists, {"High", "Mid"})

    def test_frozen_once_stage2_scoring_started(self):
        final_rnd = make_round(name="Coronation", max_score=25, order=9, stage=Round.STAGE_FINAL)
        judge = make_judge(email="w2@event.local")
        add_score(final_rnd, self.high, judge, 10)
        resp = self._advance()
        body = resp.content.decode()
        self.assertIn("frozen", body)
        # No cast change happened.
        self.assertEqual(Candidate.objects.filter(is_finalist=True).count(), 0)

    def test_mid_swap_crash_leaves_previous_cast_intact(self):
        """Regression: wiping and re-flagging the cast was not one transaction;
        a crash between the two erased the announced finalists. The swap is now
        atomic — a simulated failure mid-swap rolls the wipe back."""
        from django.db.models.query import QuerySet

        # An earlier announce left "Low" flagged; this run must not lose it.
        Candidate.objects.filter(pk=self.low.pk).update(is_finalist=True)

        real_update = QuerySet.update

        def crash_on_reflag(queryset, **kwargs):
            if kwargs.get("is_finalist") is True:
                raise RuntimeError("simulated crash mid-swap")
            return real_update(queryset, **kwargs)

        with mock.patch.object(QuerySet, "update", crash_on_reflag):
            with self.assertRaises(RuntimeError):
                self.client.post(reverse("tabapp:advance_finalists"))

        finalists = set(
            Candidate.objects.filter(is_finalist=True).values_list("name", flat=True)
        )
        self.assertEqual(finalists, {"Low"})

    def test_non_staff_rejected(self):
        self.client.force_login(self.judge_user)
        resp = self.client.post(reverse("tabapp:advance_finalists"), follow=False)
        self.assertIn(resp.status_code, (302, 403))
        self.assertEqual(Candidate.objects.filter(is_finalist=True).count(), 0)

    def test_get_not_allowed(self):
        resp = self.client.get(reverse("tabapp:advance_finalists"))
        self.assertEqual(resp.status_code, 405)


class FinalsScoringRestrictionTests(TestCase):
    """Stage 2 rounds are scored on the announced cast only."""

    def setUp(self):
        brand = current_brand()
        brand.two_stage_enabled = True
        brand.save()
        self.user = make_user(username="judge1")
        make_judge(name="Judge One", user=self.user)
        self.final_rnd = make_round(
            name="Coronation", max_score=25, order=9, stage=Round.STAGE_FINAL
        )
        self.prelim_rnd = make_round(name="Talent", max_score=10, order=1)
        self.finalist = make_candidate(number=1, name="Alice")
        Candidate.objects.filter(pk=self.finalist.pk).update(is_finalist=True)
        self.outsider = make_candidate(number=2, name="Bea")
        self.client.force_login(self.user)
        # Broadcast seam mocked: no debounce timer outlives the test.
        patcher = mock.patch("tabapp.views.schedule_broadcast")
        patcher.start()
        self.addCleanup(patcher.stop)

    def _submit(self, candidate_id, round_obj):
        return post_json(self.client, reverse("tabapp:score_submit"), {
            "round": round_obj.id,
            "candidate": candidate_id,
            "value": 20,
        })

    def test_finalist_can_be_scored_in_stage2(self):
        resp = self._submit(self.finalist.id, self.final_rnd)
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.json()["ok"])

    def test_non_finalist_rejected_in_stage2(self):
        resp = self._submit(self.outsider.id, self.final_rnd)
        self.assertEqual(resp.status_code, 403)

    def test_prelim_round_unaffected_by_cast(self):
        resp = post_json(self.client, reverse("tabapp:score_submit"), {
            "round": self.prelim_rnd.id,
            "candidate": self.outsider.id,
            "value": 8,  # within prelim max_score of 10
        })
        self.assertEqual(resp.status_code, 200)

    def test_stage2_round_page_lists_finalists_only(self):
        resp = self.client.get(
            reverse("tabapp:score_round", args=[self.final_rnd.id])
        )
        body = resp.content.decode()
        self.assertIn("Alice", body)
        self.assertNotIn("Bea", body)

    def test_stage2_round_page_redirects_before_cast_announced(self):
        Candidate.objects.update(is_finalist=False)
        resp = self.client.get(
            reverse("tabapp:score_round", args=[self.final_rnd.id]), follow=True
        )
        self.assertRedirects(resp, reverse("tabapp:score_home"))

    def test_score_home_hides_stage2_until_announced(self):
        Candidate.objects.update(is_finalist=False)
        resp = self.client.get(reverse("tabapp:score_home"))
        self.assertNotIn("Coronation", resp.content.decode())
        Candidate.objects.update(is_finalist=True)
        resp = self.client.get(reverse("tabapp:score_home"))
        self.assertIn("Coronation", resp.content.decode())


class BoardModeTests(TestCase):
    """/board/ serves the prelim board; ?mode=final serves the finalists."""

    def setUp(self):
        self.admin = make_user(username="admin", role="admin", is_staff=True)
        self.brand = current_brand()
        self.brand.two_stage_enabled = True
        self.brand.save()
        self.client.force_login(self.admin)

    def test_default_mode_is_prelim(self):
        resp = self.client.get(reverse("tabapp:board"))
        self.assertEqual(resp.context["mode"], "prelim")

    def test_final_mode_renders_finalist_board(self):
        final_rnd = make_round(name="Coronation", max_score=25, order=9, stage=Round.STAGE_FINAL)
        cand = make_candidate(number=1, name="Alice")
        Candidate.objects.filter(pk=cand.pk).update(is_finalist=True)
        add_score(final_rnd, cand, make_judge(), 20)
        resp = self.client.get(reverse("tabapp:board") + "?mode=final")
        self.assertEqual(resp.context["mode"], "final")
        rows = resp.context["leaderboard"]
        self.assertEqual(len(rows), 1)
        self.assertAlmostEqual(rows[0]["grand_total"], 20.0)

    def test_board_data_json_follows_mode(self):
        cand = make_candidate(number=1, name="Alice")
        Candidate.objects.filter(pk=cand.pk).update(is_finalist=True)
        resp = self.client.get(reverse("tabapp:board_data") + "?mode=final")
        body = resp.json()
        self.assertEqual(body["mode"], "final")


class TwoStageSettingsTests(TestCase):
    """Event Settings exposes cast size and carryover; bad values are rejected with an error."""

    def setUp(self):
        self.admin = make_user(username="admin", role="admin", is_staff=True)
        self.brand = current_brand()
        self.client.force_login(self.admin)

    def _save_settings(self, **overrides):
        data = {
            "pageant_name": "Test Pageant",
            "slogan": "",
            "finalist_count": 3,
            "carryover_percent": 10,
        }
        data.update(overrides)
        return self.client.post(reverse("tabapp:admin_settings"), data=data, follow=True)

    def test_saves_cast_size_and_carryover(self):
        self._save_settings(finalist_count=5, carryover_percent=25)
        brand = current_brand()
        self.assertEqual(brand.finalist_count, 5)
        self.assertEqual(brand.carryover_percent, 25)

    def test_out_of_range_values_keep_previous(self):
        self._save_settings(pageant_name="Saved Name", finalist_count=5, carryover_percent=25)
        resp = self._save_settings(pageant_name="Rejected Name", finalist_count=0, carryover_percent=150)
        brand = current_brand()
        self.assertEqual(brand.finalist_count, 5)
        self.assertEqual(brand.carryover_percent, 25)
        # Nothing in the same POST was saved, and the bad fields were reported.
        self.assertEqual(brand.pageant_name, "Saved Name")
        self.assertContains(resp, "Finalist count must be between 1 and 50.")
        self.assertContains(resp, "Carryover percent must be between 0 and 100.")

    def test_non_numeric_values_rejected(self):
        resp = self._save_settings(finalist_count="three", carryover_percent="ten")
        brand = current_brand()
        self.assertEqual(brand.finalist_count, 3)
        self.assertEqual(brand.carryover_percent, 0)
        self.assertContains(resp, "Finalist count must be a whole number.")
        self.assertContains(resp, "Carryover percent must be a whole number.")

    def test_two_stage_toggle_saved(self):
        self._save_settings(two_stage_enabled="on")
        self.assertTrue(current_brand().two_stage_enabled)
        # Unchecking (key absent from POST) turns it back off.
        self._save_settings()
        self.assertFalse(current_brand().two_stage_enabled)

    def test_admin_rounds_form_saves_stage(self):
        resp = self.client.post(reverse("tabapp:admin_rounds"), data={
            "name": "Coronation", "max_score": 25, "order": 9,
            "description": "", "stage": "2",
        }, follow=True)
        rnd = Round.objects.get(name="Coronation")
        self.assertEqual(rnd.stage, Round.STAGE_FINAL)

    def test_unknown_stage_falls_back_to_prelim(self):
        self.client.post(reverse("tabapp:admin_rounds"), data={
            "name": "Weird", "max_score": 10, "order": 9,
            "description": "", "stage": "7",
        }, follow=True)
        rnd = Round.objects.get(name="Weird")
        self.assertEqual(rnd.stage, Round.STAGE_PRELIM)


class ResetClearsCastTests(TestCase):
    """Resetting scores also clears the finalist cast (view + command)."""

    def setUp(self):
        self.admin = make_user(username="admin", role="admin", is_staff=True)
        self.client.force_login(self.admin)
        cand = make_candidate(number=1, name="Alice")
        Candidate.objects.filter(pk=cand.pk).update(is_finalist=True)
        # The reset view now broadcasts; keep real debounce timers out of the suite.
        patcher = mock.patch("tabapp.views.schedule_broadcast")
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_reset_view_clears_finalists(self):
        self.client.post(reverse("tabapp:reset_scores"), follow=True)
        self.assertEqual(Candidate.objects.filter(is_finalist=True).count(), 0)

    def test_reset_command_clears_finalists(self):
        from django.core.management import call_command
        from io import StringIO
        out = StringIO()
        call_command("reset_scores", "--yes", stdout=out)
        self.assertEqual(Candidate.objects.filter(is_finalist=True).count(), 0)
        self.assertIn("cleared 1 finalist(s)", out.getvalue())


class FinalResultsTwoStageTests(TestCase):
    """The printable sheet announces the finalists once the cast exists."""

    def setUp(self):
        brand = current_brand()
        brand.two_stage_enabled = True
        brand.save()
        self.admin = make_user(username="admin", role="admin", is_staff=True)
        self.client.force_login(self.admin)

    def test_falls_back_to_prelim_board_without_finalists(self):
        cand = make_candidate(number=1, name="Alice")
        add_score(make_round(name="Talent"), cand, make_judge(), 8)
        resp = self.client.get(reverse("tabapp:final_results"))
        self.assertFalse(resp.context["is_final_stage"])
        self.assertEqual(len(resp.context["leaderboard"]), 1)

    def test_announces_finalist_board_with_cast(self):
        final_rnd = make_round(
            name="Coronation", max_score=25, order=9, stage=Round.STAGE_FINAL
        )
        cand = make_candidate(number=1, name="Alice")
        Candidate.objects.filter(pk=cand.pk).update(is_finalist=True)
        add_score(final_rnd, cand, make_judge(), 20)
        resp = self.client.get(reverse("tabapp:final_results"))
        self.assertTrue(resp.context["is_final_stage"])
        rows = resp.context["leaderboard"]
        self.assertEqual([r["name"] for r in rows], ["Alice"])
        # Only Stage 2 rounds show on the finals sheet.
        self.assertEqual([r.name for r in resp.context["rounds"]], ["Coronation"])


class SingleStageModeTests(TestCase):
    """Toggle OFF (the default): one stage, every round, every candidate."""

    def setUp(self):
        # Brand ships with two_stage_enabled=False; nothing to enable here.
        self.assertFalse(current_brand().two_stage_enabled)
        self.prelim_rnd = make_round(name="Talent", max_score=10, order=1, stage=Round.STAGE_PRELIM)
        self.final_rnd = make_round(name="Coronation", max_score=25, order=9, stage=Round.STAGE_FINAL)
        self.cand = make_candidate(number=1, name="Alice")
        self.judge = make_judge()
        # Broadcast seam mocked: no debounce timer outlives the test.
        patcher = mock.patch("tabapp.views.schedule_broadcast")
        patcher.start()
        self.addCleanup(patcher.stop)

    # --- engine ---------------------------------------------------------

    def test_default_brand_is_single_stage(self):
        self.assertFalse(Brand._meta.get_field("two_stage_enabled").default)

    def test_leaderboard_includes_all_rounds_when_off(self):
        add_score(self.prelim_rnd, self.cand, self.judge, 8)
        add_score(self.final_rnd, self.cand, self.judge, 20)
        board = compute_leaderboard()
        self.assertEqual(
            sorted(r["round"] for r in board[0]["rounds"]), ["Coronation", "Talent"]
        )
        self.assertAlmostEqual(board[0]["grand_total"], 28.0)

    def test_stale_finalist_flags_are_hidden_when_off(self):
        Candidate.objects.filter(pk=self.cand.pk).update(is_finalist=True)
        add_score(self.prelim_rnd, self.cand, self.judge, 8)
        board = compute_leaderboard()
        self.assertFalse(board[0]["is_finalist"])

    def test_finalist_board_is_empty_when_off(self):
        Candidate.objects.filter(pk=self.cand.pk).update(is_finalist=True)
        add_score(self.final_rnd, self.cand, self.judge, 20)
        self.assertEqual(compute_finalist_board(), [])

    # --- HTTP surfaces ----------------------------------------------------

    def test_non_finalist_can_be_scored_in_stage2_when_off(self):
        judge_user = make_user(username="judge_s1")
        make_judge(name="Judge S1", user=judge_user, email="s1@event.local")
        self.client.force_login(judge_user)
        resp = post_json(
            self.client, reverse("tabapp:score_submit"),
            {"round": self.final_rnd.id, "candidate": self.cand.id, "value": 20},
        )
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.json()["ok"])

    def test_stage2_round_page_lists_every_candidate_when_off(self):
        admin = make_user(username="admin", role="admin", is_staff=True)
        self.client.force_login(admin)
        resp = self.client.get(
            reverse("tabapp:score_round", args=[self.final_rnd.id])
        )
        # No cast announced; the page must NOT bounce to score_home.
        self.assertEqual(resp.status_code, 200)
        self.assertIn("Alice", resp.content.decode())

    def test_score_home_shows_stage2_rounds_without_cast_when_off(self):
        admin = make_user(username="admin", role="admin", is_staff=True)
        self.client.force_login(admin)
        resp = self.client.get(reverse("tabapp:score_home"))
        self.assertIn("Coronation", resp.content.decode())

    def test_final_mode_falls_back_to_prelim_when_off(self):
        admin = make_user(username="admin", role="admin", is_staff=True)
        self.client.force_login(admin)
        resp = self.client.get(reverse("tabapp:board") + "?mode=final")
        self.assertEqual(resp.context["mode"], "prelim")

    def test_board_data_final_mode_falls_back_when_off(self):
        admin = make_user(username="admin", role="admin", is_staff=True)
        self.client.force_login(admin)
        resp = self.client.get(reverse("tabapp:board_data") + "?mode=final")
        self.assertEqual(resp.json()["mode"], "prelim")

    def test_advance_rejected_when_off(self):
        admin = make_user(username="admin", role="admin", is_staff=True)
        self.client.force_login(admin)
        resp = self.client.post(
            reverse("tabapp:advance_finalists"), follow=True
        )
        self.assertEqual(Candidate.objects.filter(is_finalist=True).count(), 0)

    def test_final_results_always_whole_event_when_off(self):
        admin = make_user(username="admin", role="admin", is_staff=True)
        # Even with a stale cast flag, the printed sheet stays single-stage.
        Candidate.objects.filter(pk=self.cand.pk).update(is_finalist=True)
        add_score(self.prelim_rnd, self.cand, self.judge, 8)
        add_score(self.final_rnd, self.cand, self.judge, 20)
        self.client.force_login(admin)
        resp = self.client.get(reverse("tabapp:final_results"))
        self.assertFalse(resp.context["is_final_stage"])
        self.assertEqual(
            sorted(r.name for r in resp.context["rounds"]), ["Coronation", "Talent"]
        )

    def test_advance_button_hidden_from_board_template(self):
        admin = make_user(username="admin", role="admin", is_staff=True)
        self.client.force_login(admin)
        resp = self.client.get(reverse("tabapp:board"))
        body = resp.content.decode()
        self.assertNotIn("Advance Finalists", body)
