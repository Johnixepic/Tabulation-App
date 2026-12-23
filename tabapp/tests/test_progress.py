"""Judge progress / coverage matrix page (admin, /manage/progress/)."""
from django.test import Client, TestCase
from django.urls import reverse

from .helpers import add_score, make_candidate, make_judge, make_round, make_user


def staff_client(username="boss"):
    user = make_user(username=username, role="admin", is_staff=True)
    client = Client()
    client.force_login(user)
    return client


class AdminProgressTests(TestCase):
    def test_non_staff_redirected(self):
        user = make_user(username="judgey")
        client = Client()
        client.force_login(user)
        resp = client.get(reverse("tabapp:admin_progress"))
        # Not following the redirect: /board/ itself bounces to login when private.
        self.assertRedirects(resp, reverse("tabapp:board"), fetch_redirect_response=False)

    def test_matrix_counts_and_levels(self):
        rnd = make_round(max_score=10)
        cands = [make_candidate(number=i, name=n) for i, n in enumerate(["A", "B", "C"], start=1)]
        ada = make_judge(name="Ada")
        Bea = make_judge(name="Bea")
        # Ada scored 2 of 3; Bea scored all 3.
        add_score(rnd, cands[0], ada, 8)
        add_score(rnd, cands[1], ada, 9)
        for c in cands:
            add_score(rnd, c, Bea, 7)

        resp = staff_client().get(reverse("tabapp:admin_progress"))
        self.assertEqual(resp.status_code, 200)
        rows = resp.context["rows"]
        self.assertEqual([r["judge"].name for r in rows], ["Ada", "Bea"])

        ada_cells, Bea_cells = rows[0]["cells"], rows[1]["cells"]
        self.assertEqual(ada_cells[0]["level"], "part")
        self.assertEqual(ada_cells[0]["label"], "2 / 3")
        self.assertEqual(Bea_cells[0]["level"], "full")
        self.assertIn("3", Bea_cells[0]["label"])

        self.assertEqual(rows[0]["total"], 2)
        self.assertEqual(rows[1]["total"], 3)
        self.assertIsNotNone(rows[0]["last"])

    def test_unscored_judge_shows_dash(self):
        rnd = make_round(max_score=10)
        make_candidate(number=1, name="A")
        make_judge(name="Solo")  # no scores at all

        resp = staff_client().get(reverse("tabapp:admin_progress"))
        row = resp.context["rows"][0]
        self.assertEqual(row["cells"][0]["level"], "none")
        self.assertEqual(row["cells"][0]["label"], "-")
        self.assertEqual(row["total"], 0)
        self.assertIsNone(row["last"])

    def test_empty_state_no_judges(self):
        make_round(max_score=10)  # rounds exist, so we land on the "no judges" branch
        resp = staff_client().get(reverse("tabapp:admin_progress"))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "No judges configured")

    def test_staff_linked_judges_excluded_from_matrix(self):
        """Admin accounts keeping a Judge identity are not scoring judges."""
        make_round(max_score=10)
        staff_user = make_user(username="bossjudge", role="admin", is_staff=True)
        make_judge(name="Staffy", user=staff_user)          # staff-linked: hidden
        make_judge(name="Plain")                            # unlinked: stays
        linked_user = make_user(username="realjudge")
        make_judge(name="RealJudge", user=linked_user)      # non-staff linked: stays

        resp = staff_client().get(reverse("tabapp:admin_progress"))
        names = [r["judge"].name for r in resp.context["rows"]]
        self.assertNotIn("Staffy", names)
        self.assertIn("Plain", names)
        self.assertIn("RealJudge", names)

    def test_inactive_candidates_excluded_from_denominator(self):
        rnd = make_round(max_score=10)
        active = make_candidate(number=1, name="Active", active=True)
        make_candidate(number=2, name="Withdrawn", active=False)
        judge = make_judge(name="Ada")
        add_score(rnd, active, judge, 5)

        resp = staff_client().get(reverse("tabapp:admin_progress"))
        cell = resp.context["rows"][0]["cells"][0]
        # Only the active candidate counts toward coverage.
        self.assertEqual(cell["level"], "full")

    def test_inactive_candidate_scores_excluded_from_numerator_and_total(self):
        """R5/R6: a withdrawn candidate's score must not inflate coverage/totals."""
        rnd = make_round(max_score=10)
        active = make_candidate(number=1, name="Active", active=True)
        withdrawn = make_candidate(number=2, name="Withdrawn", active=False)
        judge = make_judge(name="Ada")
        add_score(rnd, active, judge, 5)
        add_score(rnd, withdrawn, judge, 6)

        resp = staff_client().get(reverse("tabapp:admin_progress"))
        row = resp.context["rows"][0]
        cell = row["cells"][0]
        # 1 active score / 1 active candidate -> full, label "1" (not "2 / 1").
        self.assertEqual(cell["level"], "full")
        self.assertEqual(cell["label"], "1")
        self.assertEqual(row["total"], 1)