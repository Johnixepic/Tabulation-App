"""Judge-facing flows: login routing, brand JSON, scoring screens, score submit."""
import json
from unittest import mock

from django.test import TestCase
from django.urls import reverse

from tabapp import views
from tabapp.models import Score

from .helpers import (
    add_score,
    make_candidate,
    make_judge,
    make_round,
    make_user,
    seed_five_rounds,
)


def post_json(client, url, payload):
    return client.post(
        url, data=json.dumps(payload), content_type="application/json"
    )


class IndexRoutingTests(TestCase):
    def test_anonymous_goes_to_login(self):
        resp = self.client.get(reverse("tabapp:index"))
        self.assertRedirects(resp, reverse("tabapp:login"))

    def test_admin_role_goes_to_board(self):
        make_user(username="boss", role="admin", is_staff=True)
        self.client.force_login(_user("boss"))
        resp = self.client.get(reverse("tabapp:index"))
        self.assertRedirects(resp, reverse("tabapp:board"))

    def test_judge_role_goes_to_score_home(self):
        make_user(username="judgey")
        self.client.force_login(_user("judgey"))
        resp = self.client.get(reverse("tabapp:index"))
        self.assertRedirects(resp, reverse("tabapp:score_home"))


def _user(username):
    from tabapp.models import User

    return User.objects.get(username=username)


class LoginTests(TestCase):
    def test_login_page_renders_with_brand(self):
        resp = self.client.get(reverse("tabapp:login"))
        self.assertEqual(resp.status_code, 200)
        self.assertIn("brand", resp.context)

    def test_login_form_posts_username_field(self):
        # Regression: the form must POST "username" (what AuthenticationForm
        # reads), not "email"; a mismatched field name silently breaks login.
        html = self.client.get(reverse("tabapp:login")).content.decode()
        self.assertIn('name="username"', html)
        self.assertNotIn('name="email"', html)

    def test_staff_lands_on_board_judge_lands_on_score_home(self):
        admin = make_user(username="boss", role="admin", is_staff=True)
        judge = make_user(username="judgey")
        for user, target in ((admin, "board"), (judge, "score_home")):
            with self.subTest(user=user.username):
                self.client.logout()
                resp = self.client.post(
                    reverse("tabapp:login"),
                    {"username": user.username, "password": "judge123"},
                )
                self.assertRedirects(resp, reverse(f"tabapp:{target}"))

    def test_bad_credentials_stay_on_login(self):
        make_user(username="judgey")
        resp = self.client.post(
            reverse("tabapp:login"), {"username": "judgey", "password": "wrong"}
        )
        self.assertEqual(resp.status_code, 200)  # re-renders form
        self.assertFalse("_auth_user_id" in self.client.session)
        # Regression: the failure must be VISIBLE; invalid credentials used to
        # re-render the card silently with no feedback at all.
        self.assertTrue(resp.context["form"].errors)
        html = resp.content.decode()
        self.assertIn("login-error", html)
        self.assertIn("Please enter a correct", html)  # Django's generic invalid-login text

    def test_unknown_username_shows_same_generic_error(self):
        make_user(username="judgey")
        resp = self.client.post(
            reverse("tabapp:login"), {"username": "nobody", "password": "x"}
        )
        self.assertEqual(resp.status_code, 200)
        html = resp.content.decode()
        self.assertIn("login-error", html)
        # Never reveal whether the account exists.
        self.assertNotIn("judgey", html)

    def test_missing_fields_show_errors(self):
        resp = self.client.post(reverse("tabapp:login"), {})
        self.assertEqual(resp.status_code, 200)
        self.assertIn("login-error", resp.content.decode())

    def test_logout_view_works(self):
        # Regression: /logout/ used to 500 with NameError (logout not imported).
        user = make_user(username="judgey")
        self.client.force_login(user)
        resp = self.client.get(reverse("tabapp:logout"), follow=True)
        self.assertRedirects(resp, reverse("tabapp:login"))
        self.assertFalse("_auth_user_id" in self.client.session)


class BrandJsonTests(TestCase):
    def test_public_endpoint_lists_rounds_without_auth(self):
        rounds = seed_five_rounds()
        resp = self.client.get(reverse("tabapp:brand_json"))
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertIn("pageant_name", data)
        self.assertEqual(
            [(r["id"], r["name"], r["max"]) for r in data["rounds"]],
            [(r.pk, r.name, r.max_score) for r in rounds],
        )


class ScoreScreenTests(TestCase):
    def setUp(self):
        self.judge_user = make_user(username="jane")
        self.judge = make_judge(name="Jane", email="jane@event.local", user=self.judge_user)

    def test_score_home_requires_login(self):
        resp = self.client.get(reverse("tabapp:score_home"))
        self.assertRedirects(resp, f"{reverse('tabapp:login')}?next={reverse('tabapp:score_home')}")

    def test_score_home_lists_rounds(self):
        seed_five_rounds()
        self.client.force_login(self.judge_user)
        resp = self.client.get(reverse("tabapp:score_home"))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(len(resp.context["rounds"]), 5)

    def test_finalized_round_redirects_away(self):
        rnd = make_round(finalized=True)
        self.client.force_login(self.judge_user)
        resp = self.client.get(reverse("tabapp:score_round", args=[rnd.pk]))
        self.assertRedirects(resp, reverse("tabapp:score_home"))

    def test_existing_inputs_are_prefilled_for_resuming(self):
        rnd = make_round(name="Talent")
        cand = make_candidate(number=1)
        add_score(rnd, cand, self.judge, "8.5")
        self.client.force_login(self.judge_user)
        resp = self.client.get(reverse("tabapp:score_round", args=[rnd.pk]))
        self.assertEqual(resp.context["values"][str(cand.pk)], "8.500")

    def test_unassigned_judge_redirected_with_warning(self):
        rnd = make_round(name="Talent")
        other = make_judge(name="Other", email="other@event.local")
        rnd.judges.add(other)
        self.client.force_login(self.judge_user)
        resp = self.client.get(reverse("tabapp:score_round", args=[rnd.pk]), follow=True)
        self.assertRedirects(resp, reverse("tabapp:score_home"))
        self.assertContains(resp, "not assigned to score Talent")

    def test_assigned_judge_can_open_round(self):
        rnd = make_round(name="Talent")
        rnd.judges.add(self.judge)
        make_candidate(number=1)
        self.client.force_login(self.judge_user)
        resp = self.client.get(reverse("tabapp:score_round", args=[rnd.pk]))
        self.assertEqual(resp.status_code, 200)

    def test_score_home_flags_unassigned_round(self):
        rnd = make_round(name="Talent")
        other = make_judge(name="Other", email="other@event.local")
        rnd.judges.add(other)
        self.client.force_login(self.judge_user)
        resp = self.client.get(reverse("tabapp:score_home"))
        self.assertContains(resp, "Not assigned")
        self.assertContains(resp, "You are not assigned to score this round.")
        self.assertNotContains(resp, reverse("tabapp:score_round", args=[rnd.pk]))

    def test_score_home_keeps_open_rounds_for_unassigned_judge(self):
        rnd = make_round(name="Talent")
        self.client.force_login(self.judge_user)
        resp = self.client.get(reverse("tabapp:score_home"))
        self.assertTrue(resp.context["rounds"][0].judge_assigned)
        self.assertContains(resp, reverse("tabapp:score_round", args=[rnd.pk]))


class ScoreSubmitTests(TestCase):
    def setUp(self):
        self.rnd = make_round(name="Talent", max_score=10)
        self.cand = make_candidate(number=1, name="Alice")
        self.judge_user = make_user(username="jane")
        self.judge = make_judge(name="Jane", email="jane@event.local", user=self.judge_user)
        self.url = reverse("tabapp:score_submit")
        # Keep the broadcast seam out of these view tests: no debounce timers
        # crossing test boundaries. The fan-out machinery itself is covered in
        # test_debounce.py and the failure policy in test_broadcast.py.
        patcher = mock.patch("tabapp.views.schedule_broadcast")
        patcher.start()
        self.addCleanup(patcher.stop)

    def payload(self, **over):
        data = {"round": self.rnd.pk, "candidate": self.cand.pk, "value": 8}
        data.update(over)
        return data

    def test_get_is_rejected(self):
        resp = self.client.get(self.url)
        self.assertEqual(resp.status_code, 405)

    def test_anonymous_without_judge_identity_is_400(self):
        resp = post_json(self.client, self.url, self.payload())
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(resp.json()["error"], "missing judge")

    def test_anonymous_payload_cannot_impersonate_via_judge_email(self):
        # Regression (R1): the judge_email fallback let any anonymous LAN client
        # submit as any judge by typing their address. The field is ignored now,
        # and an unknown address gets the same honest 400 — no 404 oracle for
        # guessing which emails belong to real judges.
        resp = post_json(self.client, self.url, self.payload(judge_email=self.judge.email))
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(resp.json()["error"], "missing judge")
        self.assertEqual(Score.objects.count(), 0)
        resp = post_json(self.client, self.url, self.payload(judge_email="ghost@event.local"))
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(Score.objects.count(), 0)

    def test_missing_fields_is_400(self):
        self.client.force_login(self.judge_user)
        resp = post_json(self.client, self.url, {"round": self.rnd.pk})
        self.assertEqual(resp.status_code, 400)

    def test_malformed_json_body_is_400_not_missing_field(self):
        # Regression (#4): corrupt JSON used to silently become {} and report
        # "missing field" — a lie about what the client actually sent.
        self.client.force_login(self.judge_user)
        resp = self.client.post(
            self.url, data="{not json", content_type="application/json"
        )
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(resp.json()["error"], "invalid request body")
        self.assertEqual(Score.objects.count(), 0)

    def test_non_object_json_bodies_are_400_not_500(self):
        # Regression (#4): valid non-object JSON used to crash on .get() -> 500.
        self.client.force_login(self.judge_user)
        for raw in ("[1, 2]", '"str"', "5", "null", "true"):
            with self.subTest(body=raw):
                resp = self.client.post(
                    self.url, data=raw, content_type="application/json"
                )
                self.assertEqual(resp.status_code, 400)
                self.assertEqual(resp.json()["error"], "invalid request body")

    def test_empty_json_body_still_reports_missing_field(self):
        # Lenient-empty contract (#4): no payload at all -> {} -> fair field errors.
        self.client.force_login(self.judge_user)
        resp = self.client.post(self.url, data="", content_type="application/json")
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(resp.json()["error"], "missing field")

    def test_body_is_parsed_once_per_request(self):
        # Regression (#4): score_submit used to call _read_json 4x per request.
        self.client.force_login(self.judge_user)
        with mock.patch("tabapp.views._read_json", wraps=views._read_json) as read:
            resp = post_json(self.client, self.url, self.payload())
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(read.call_count, 1)

    def test_invalid_round_or_candidate_is_404(self):
        self.client.force_login(self.judge_user)
        resp = post_json(self.client, self.url, self.payload(round=9999))
        self.assertEqual(resp.status_code, 404)

    def test_valid_submit_creates_score_and_returns_leaderboard(self):
        self.client.force_login(self.judge_user)
        resp = post_json(self.client, self.url, self.payload())
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertTrue(body["ok"])
        self.assertTrue(body["created"])
        self.assertEqual(Score.objects.count(), 1)
        score = Score.objects.get()
        self.assertEqual(score.judge, self.judge)
        self.assertEqual(str(score.value), "8.000")
        self.assertEqual(len(body["leaderboard"]), 1)

    def test_resubmit_same_value_is_idempotent(self):
        self.client.force_login(self.judge_user)
        first = post_json(self.client, self.url, self.payload()).json()
        second = post_json(self.client, self.url, self.payload()).json()
        self.assertTrue(first["created"])
        self.assertFalse(second["created"])
        self.assertEqual(Score.objects.count(), 1)

    def test_resubmit_different_value_updates_and_stamps_audit(self):
        add_score(self.rnd, self.cand, self.judge, 5)
        self.client.force_login(self.judge_user)
        resp = post_json(self.client, self.url, self.payload(value=9))
        self.assertFalse(resp.json()["created"])
        score = Score.objects.get()
        self.assertEqual(str(score.value), "9.000")
        self.assertIsNotNone(score.edited_at)
        self.assertEqual(score.edited_by, self.judge_user)

    def test_payload_judge_email_is_ignored_for_authenticated_judge(self):
        # R1 follow-through: with the fallback gone, a judge_email in the body is
        # dead weight — the score always belongs to the logged-in account's Judge.
        other = make_judge(name="Other", email="other@event.local")
        self.client.force_login(self.judge_user)
        resp = post_json(self.client, self.url, self.payload(judge_email="other@event.local"))
        self.assertTrue(resp.json()["ok"])
        score = Score.objects.get()
        self.assertEqual(score.judge, self.judge)
        self.assertNotEqual(score.judge, other)

    def test_unlinked_account_self_heals_from_orphan_judge(self):
        # Regression: an account created outside seed_event can lose its Judge
        # link, which used to fail every submit with a bare "missing judge".
        orphan = make_judge(name="Orphan", email="orphan@event.local")  # user=None
        lone_user = make_user(username="orphan", email="orphan@event.local")
        self.client.force_login(lone_user)
        resp = post_json(self.client, self.url, self.payload())
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.json()["ok"])
        orphan.refresh_from_db()
        self.assertEqual(orphan.user, lone_user)
        self.assertEqual(Score.objects.get().judge, orphan)

    def test_self_heal_never_steals_a_linked_judge(self):
        owner = make_user(username="owner", email="dupe@event.local")
        linked = make_judge(name="Owner", email="dupe@event.local", user=owner)
        stray = make_user(username="stray", email="dupe@event.local")  # same email, no link
        self.client.force_login(stray)
        resp = post_json(self.client, self.url, self.payload())
        self.assertEqual(resp.status_code, 400)
        linked.refresh_from_db()
        self.assertEqual(linked.user, owner)

    def test_authed_without_profile_is_400_with_link_hint(self):
        loose = make_user(username="loose", email="loose@event.local")  # no Judge at all
        self.client.force_login(loose)
        resp = post_json(self.client, self.url, self.payload())
        self.assertEqual(resp.status_code, 400)
        self.assertIn("link", resp.json()["error"])

    def test_finalized_round_is_locked(self):
        self.rnd.finalized = True
        self.rnd.save()
        self.client.force_login(self.judge_user)
        resp = post_json(self.client, self.url, self.payload())
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(resp.json()["error"], "round is locked")

    def test_unassigned_judge_is_403_when_round_has_assignments(self):
        assigned = make_judge(name="Assigned", email="assigned@event.local")
        self.rnd.judges.set([assigned])
        self.client.force_login(self.judge_user)  # Jane is NOT assigned
        resp = post_json(self.client, self.url, self.payload())
        self.assertEqual(resp.status_code, 403)
        self.assertEqual(resp.json()["error"], "not assigned to this round")
        self.assertEqual(Score.objects.count(), 0)

    def test_assigned_judge_may_score(self):
        self.rnd.judges.set([self.judge])
        self.client.force_login(self.judge_user)
        resp = post_json(self.client, self.url, self.payload())
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(Score.objects.count(), 1)

    def test_empty_assignment_means_all_judges_may_score(self):
        self.assertFalse(self.rnd.judges.exists())
        self.client.force_login(self.judge_user)
        resp = post_json(self.client, self.url, self.payload())
        self.assertEqual(resp.status_code, 200)

    def test_out_of_range_values_are_400(self):
        self.client.force_login(self.judge_user)
        for bad in (11, -1, "999"):
            with self.subTest(value=bad):
                resp = post_json(self.client, self.url, self.payload(value=bad))
                self.assertEqual(resp.status_code, 400)
                self.assertIn("out of range", resp.json()["error"])
        self.assertEqual(Score.objects.count(), 0)

    def test_non_numeric_value_is_400_not_500(self):
        self.client.force_login(self.judge_user)
        resp = post_json(self.client, self.url, self.payload(value="abc"))
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(resp.json()["error"], "invalid score value")
        self.assertEqual(Score.objects.count(), 0)

    def test_boundary_values_are_accepted(self):
        self.client.force_login(self.judge_user)
        for good in (0, 10):
            with self.subTest(value=good):
                resp = post_json(self.client, self.url, self.payload(value=good))
                self.assertEqual(resp.status_code, 200)


class MinScoreTests(TestCase):
    """Round.min_score is an input floor: below it a submit is rejected."""

    def setUp(self):
        self.rnd = make_round(name="Interview", max_score=30, min_score=5)
        self.cand = make_candidate(number=1, name="Alice")
        self.judge_user = make_user(username="jane")
        make_judge(name="Jane", email="jane@event.local", user=self.judge_user)
        self.url = reverse("tabapp:score_submit")
        # Broadcast seam mocked so no debounce timer outlives the test.
        patcher = mock.patch("tabapp.views.schedule_broadcast")
        patcher.start()
        self.addCleanup(patcher.stop)

    def payload(self, value):
        return {"round": self.rnd.pk, "candidate": self.cand.pk, "value": value}

    def submit(self, value):
        self.client.force_login(self.judge_user)
        return post_json(self.client, self.url, self.payload(value))

    def test_below_min_is_rejected(self):
        for bad in (4.999, 0, -3):
            with self.subTest(value=bad):
                resp = self.submit(bad)
                self.assertEqual(resp.status_code, 400)
                self.assertIn("out of range", resp.json()["error"])
        self.assertEqual(Score.objects.count(), 0)

    def test_at_min_is_accepted(self):
        resp = self.submit(5)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(str(Score.objects.get().value), "5.000")

    def test_between_min_and_max_is_accepted(self):
        self.assertEqual(self.submit(17.5).status_code, 200)

    def test_above_max_still_rejected(self):
        resp = self.submit(31)
        self.assertEqual(resp.status_code, 400)
        self.assertIn("out of range", resp.json()["error"])

    def test_error_message_carries_the_bounds(self):
        resp = self.submit(1)
        self.assertEqual(resp.json()["error"], "out of range (5–30)")

    def test_default_zero_min_changes_nothing(self):
        plain = make_round(name="Talent", max_score=10)  # min_score defaults to 0
        self.client.force_login(self.judge_user)
        resp = post_json(
            self.client, self.url,
            {"round": plain.pk, "candidate": self.cand.pk, "value": 0},
        )
        self.assertEqual(resp.status_code, 200)