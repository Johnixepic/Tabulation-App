"""Model-layer tests: constraints, ordering, defaults, singleton behaviour."""
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase

from tabapp.models import Brand, Candidate, Judge, Round, Score, User

from .helpers import add_score, make_candidate, make_judge, make_round, make_user


class UserModelTests(TestCase):
    def test_default_role_is_judge(self):
        user = make_user()
        self.assertEqual(user.role, User.ROLE_JUDGE)
        self.assertFalse(user.is_admin())

    def test_admin_role_flag(self):
        admin = make_user(username="root", role="admin", is_staff=True)
        self.assertTrue(admin.is_admin())


class BrandTests(TestCase):
    def test_clean_rejects_non_dict_palette(self):
        # Regression (#7 write path): Django admin validates forms with
        # full_clean(); a bare string/list palette must fail at the source.
        for poisoned in ("oops", [1, 2], 5, None):
            with self.subTest(palette=poisoned):
                brand = Brand(palette=poisoned)
                with self.assertRaises(ValidationError):
                    brand.clean()

    def test_clean_accepts_object_of_strings(self):
        Brand(palette={"primary": "#111827"}).clean()  # no raise
        Brand(palette={}).clean()  # empty is harmless: renders :root defaults

    def test_clean_rejects_non_string_values(self):
        with self.assertRaises(ValidationError):
            Brand(palette={"primary": 5}).clean()

    def test_default_palette_is_not_shared_between_instances(self):
        # The default must be a callable, not a module-level dict literal:
        # otherwise every Brand would mutate the same object.
        b1 = Brand(pageant_name="A")
        b2 = Brand(pageant_name="B")
        b1.palette["primary"] = "#000000"
        self.assertNotEqual(b1.palette["primary"], b2.palette["primary"])

    def test_str_falls_back_to_brand(self):
        self.assertEqual(str(Brand(pageant_name="")), "Brand")

    def test_board_public_default_false(self):
        self.assertFalse(Brand().board_public)


class CandidateTests(TestCase):
    def test_number_is_unique(self):
        make_candidate(number=7, name="A")
        with self.assertRaises(IntegrityError), transaction.atomic():
            make_candidate(number=7, name="B")

    def test_ordering_by_number(self):
        make_candidate(number=30, name="C")
        make_candidate(number=10, name="A")
        make_candidate(number=20, name="B")
        self.assertEqual([c.number for c in Candidate.objects.all()], [10, 20, 30])

    def test_str_includes_number_and_name(self):
        self.assertEqual(str(make_candidate(number=5, name="Bea")), "5. Bea")


class RoundTests(TestCase):
    def test_ordering_by_order_then_name(self):
        make_round(name="Zeta", order=2)
        make_round(name="Alpha", order=1)
        make_round(name="Beta", order=1)
        self.assertEqual([r.name for r in Round.objects.all()], ["Alpha", "Beta", "Zeta"])

    def test_finalized_defaults_false(self):
        self.assertFalse(make_round().finalized)


class JudgeTests(TestCase):
    def test_email_unique(self):
        make_judge(email="dup@event.local")
        with self.assertRaises(IntegrityError), transaction.atomic():
            make_judge(name="Dup Two", email="dup@event.local")

    def test_user_link_is_optional_and_cascades_null(self):
        user = make_user(username="linked")
        judge = make_judge(email="linked@event.local", user=user)
        self.assertEqual(judge.user, user)
        user.delete()
        judge.refresh_from_db()
        self.assertIsNone(judge.user)  # SET_NULL, not CASCADE


class ScoreTests(TestCase):
    def setUp(self):
        self.rnd = make_round()
        self.cand = make_candidate()
        self.judge = make_judge()

    def test_one_input_per_judge_candidate_round(self):
        add_score(self.rnd, self.cand, self.judge, 8)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Score.objects.create(
                round_field=self.rnd, candidate=self.cand, judge=self.judge, value=9
            )

    def test_same_judge_may_score_different_rounds_and_candidates(self):
        other_round = make_round(name="Talent", order=2)
        other_cand = make_candidate(number=2, name="Bea")
        add_score(self.rnd, self.cand, self.judge, 8)
        add_score(other_round, self.cand, self.judge, 7)
        add_score(self.rnd, other_cand, self.judge, 6)
        self.assertEqual(Score.objects.count(), 3)

    def test_value_keeps_three_decimal_places(self):
        score = add_score(self.rnd, self.cand, self.judge, "8.125")
        score.refresh_from_db()
        self.assertEqual(score.value, Decimal("8.125"))

    def test_audit_fields_default(self):
        score = add_score(self.rnd, self.cand, self.judge, 8)
        self.assertIsNotNone(score.created_at)
        self.assertIsNone(score.edited_at)
        self.assertIsNone(score.edited_by)

    def test_deleting_candidate_cascades_to_scores(self):
        add_score(self.rnd, self.cand, self.judge, 8)
        self.cand.delete()
        self.assertEqual(Score.objects.count(), 0)

    def test_str_format(self):
        score = add_score(self.rnd, self.cand, self.judge, 8)
        self.assertIn(str(self.cand), str(score))
        self.assertIn(self.rnd.name, str(score))