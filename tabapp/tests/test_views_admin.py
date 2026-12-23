"""Staff/admin flows: board gating, finalize, CRUD screens, export, reset, branding."""
import base64
import json
import tempfile
from decimal import Decimal
from unittest import mock

from django.test import TestCase, override_settings
from django.urls import reverse

from tabapp.models import Brand, Candidate, Judge, Round, Score, User

from .helpers import (
    add_score,
    make_candidate,
    make_judge,
    make_round,
    make_user,
    seed_five_rounds,
)

# 1x1 transparent PNG: enough for ImageField uploads in tests.
TINY_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)


def staff_client(username="boss"):
    user = make_user(username=username, role="admin", is_staff=True)
    client = _new_client()
    client.force_login(user)
    return client


def _new_client():
    from django.test import Client

    return Client()


class BoardGatingTests(TestCase):
    def setUp(self):
        self.brand = Brand.objects.get_or_create(pk=1)[0]

    def test_anonymous_blocked_when_board_private(self):
        self.brand.board_public = False
        self.brand.save()
        resp = self.client.get(reverse("tabapp:board"))
        self.assertRedirects(resp, reverse("tabapp:login"))

    def test_anonymous_allowed_when_board_public(self):
        self.brand.board_public = True
        self.brand.save()
        resp = self.client.get(reverse("tabapp:board"))
        self.assertEqual(resp.status_code, 200)

    def test_staff_always_allowed(self):
        self.brand.board_public = False
        self.brand.save()
        staff = make_user(username="boss", role="admin", is_staff=True)
        self.client.force_login(staff)
        resp = self.client.get(reverse("tabapp:board"))
        self.assertEqual(resp.status_code, 200)

    def test_board_data_json_gating(self):
        url = reverse("tabapp:board_data")
        self.brand.board_public = False
        self.brand.save()
        self.assertEqual(self.client.get(url).status_code, 403)  # anonymous, private

        self.brand.board_public = True
        self.brand.save()
        resp = self.client.get(url)
        self.assertEqual(resp.status_code, 200)
        self.assertIn("leaderboard", resp.json())

    def test_board_data_staff_bypasses_public_flag(self):
        self.brand.board_public = False
        self.brand.save()
        staff = make_user(username="boss", role="admin", is_staff=True)
        self.client.force_login(staff)
        self.assertEqual(self.client.get(reverse("tabapp:board_data")).status_code, 200)


class FinalizeRoundTests(TestCase):
    def setUp(self):
        self.rnd = make_round(name="Talent")

    def test_anonymous_redirected_to_login(self):
        url = reverse("tabapp:finalize_round", args=[self.rnd.pk])
        resp = self.client.post(url)
        # login_required sends anonymous users back to the current URL.
        self.assertRedirects(resp, f"{reverse('tabapp:login')}?next={url}")

    def test_non_staff_judge_bounced_to_board(self):
        judge_user = make_user(username="jane")
        self.client.force_login(judge_user)
        resp = self.client.post(reverse("tabapp:finalize_round", args=[self.rnd.pk]))
        # Not following the redirect: /board/ itself bounces to login when the board is private.
        self.assertRedirects(resp, reverse("tabapp:board"), fetch_redirect_response=False)
        self.rnd.refresh_from_db()
        self.assertFalse(self.rnd.finalized)

    def test_staff_locks_and_unlocks_with_explicit_action(self):
        url = reverse("tabapp:finalize_round", args=[self.rnd.pk])
        client = staff_client()
        client.post(url, {"action": "lock"})
        self.rnd.refresh_from_db()
        self.assertTrue(self.rnd.finalized)
        client.post(url, {"action": "unlock"})
        self.rnd.refresh_from_db()
        self.assertFalse(self.rnd.finalized)

    def test_get_never_changes_state(self):
        url = reverse("tabapp:finalize_round", args=[self.rnd.pk])
        resp = staff_client().get(url)
        self.assertEqual(resp.status_code, 405)
        self.rnd.refresh_from_db()
        self.assertFalse(self.rnd.finalized)

    def test_missing_or_unknown_action_changes_nothing(self):
        url = reverse("tabapp:finalize_round", args=[self.rnd.pk])
        client = staff_client()
        resp = client.post(url, {})
        self.assertRedirects(resp, reverse("tabapp:board"), fetch_redirect_response=False)
        resp = client.post(url, {"action": "yeet"})
        self.assertRedirects(resp, reverse("tabapp:board"), fetch_redirect_response=False)
        self.rnd.refresh_from_db()
        self.assertFalse(self.rnd.finalized)

    def test_unlock_of_open_round_is_idempotent(self):
        url = reverse("tabapp:finalize_round", args=[self.rnd.pk])
        staff_client().post(url, {"action": "unlock"})
        self.rnd.refresh_from_db()
        self.assertFalse(self.rnd.finalized)


class AdminDashboardTests(TestCase):
    def test_non_staff_redirected(self):
        judge_user = make_user(username="jane")
        self.client.force_login(judge_user)
        resp = self.client.get(reverse("tabapp:admin_dashboard"))
        # Not following the redirect: /board/ itself bounces to login when the board is private.
        self.assertRedirects(resp, reverse("tabapp:board"), fetch_redirect_response=False)

    def test_staff_sees_counts(self):
        seed_five_rounds()
        make_candidate(number=1)
        make_judge()
        client = staff_client()
        resp = client.get(reverse("tabapp:admin_dashboard"))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.context["round_count"], 5)
        self.assertEqual(resp.context["candidate_count"], 1)
        self.assertEqual(resp.context["judge_count"], 1)

    def test_footer_shows_release_version(self):
        from pathlib import Path

        from tabapp.templatetags.tabapp_tags import app_version

        expected = (Path(__file__).resolve().parents[2] / "VERSION").read_text().strip()
        self.assertEqual(app_version(), expected)
        resp = staff_client().get(reverse("tabapp:admin_dashboard"))
        self.assertContains(resp, f"Tabulation App v{expected}")


class AdminJudgesTests(TestCase):
    url = None

    def setUp(self):
        self.url = reverse("tabapp:admin_judges")

    def test_create_judge_makes_working_login(self):
        client = staff_client()
        resp = client.post(
            self.url, {"name": "Jane Doe", "email": "jane@event.local", "password": "judge123"}
        )
        self.assertRedirects(resp, self.url)
        judge = Judge.objects.get(email="jane@event.local")
        self.assertEqual(judge.name, "Jane Doe")
        self.assertIsNotNone(judge.user)
        # The linked login actually works.
        fresh = _new_client()
        self.assertTrue(
            fresh.login(username="jane@event.local", password="judge123")
        )

    def test_update_judge_changes_name_and_email(self):
        judge = make_judge(name="Old Name", email="old@event.local")
        client = staff_client()
        client.post(
            self.url,
            {"id": judge.pk, "name": "New Name", "email": "new@event.local"},
        )
        judge.refresh_from_db()
        self.assertEqual(judge.name, "New Name")
        self.assertEqual(judge.email, "new@event.local")

    def test_duplicate_judge_email_rejected(self):
        make_judge(name="Jane Doe", email="jane@event.local")
        client = staff_client()
        resp = client.post(
            self.url, {"name": "Impostor", "email": "jane@event.local"}, follow=True
        )
        text = " ".join(str(m) for m in resp.context["messages"])
        self.assertIn("already used", text)
        self.assertEqual(Judge.objects.count(), 1)

    def test_create_judge_with_explicit_username_logs_in(self):
        """The form's Login Username field is the account's actual login name."""
        client = staff_client()
        client.post(
            self.url,
            {
                "name": "Jane Doe",
                "email": "jane@event.local",
                "username": "judgejane",
                "password": "judge123",
            },
        )
        judge = Judge.objects.get(email="jane@event.local")
        self.assertEqual(judge.user.username, "judgejane")
        fresh = _new_client()
        self.assertTrue(fresh.login(username="judgejane", password="judge123"))
        # The email is no longer a login name when an explicit username was given.
        self.assertFalse(fresh.login(username="jane@event.local", password="judge123"))

    def test_update_judge_can_change_login_username(self):
        judge = make_judge(
            name="Jane Doe", email="jane@event.local", user=make_user(username="oldlogin")
        )
        client = staff_client()
        client.post(
            self.url,
            {"id": judge.pk, "name": "Jane D.", "email": "jane@event.local", "username": "newlogin"},
        )
        judge.refresh_from_db()
        self.assertEqual(judge.user.username, "newlogin")
        fresh = _new_client()
        self.assertTrue(fresh.login(username="newlogin", password="judge123"))
        self.assertFalse(fresh.login(username="oldlogin", password="judge123"))

    def test_create_rejects_taken_username(self):
        make_user(username="taken")
        client = staff_client()
        resp = client.post(
            self.url,
            {"name": "Someone", "email": "new@event.local", "username": "taken", "password": "judge123"},
            follow=True,
        )
        text = " ".join(str(m) for m in resp.context["messages"])
        self.assertIn("already taken", text)
        self.assertEqual(Judge.objects.count(), 0)

    def test_create_without_password_is_rejected(self):
        """A judge account without a password could never log in; refuse it up front."""
        client = staff_client()
        resp = client.post(
            self.url, {"name": "No Pass", "email": "np@event.local"}, follow=True
        )
        text = " ".join(str(m) for m in resp.context["messages"])
        self.assertIn("password", text.lower())
        self.assertEqual(Judge.objects.count(), 0)
        self.assertFalse(User.objects.filter(username="np@event.local").exists())

    def test_non_staff_redirected(self):
        judge_user = make_user(username="jane")
        self.client.force_login(judge_user)
        resp = self.client.get(self.url)
        # Not following the redirect: /board/ itself bounces to login when the board is private.
        self.assertRedirects(resp, reverse("tabapp:board"), fetch_redirect_response=False)


class AdminCandidatesTests(TestCase):
    def setUp(self):
        self.url = reverse("tabapp:admin_candidates")

    def test_create_and_update_candidate(self):
        client = staff_client()
        client.post(self.url, {"name": "Alice", "number": 1})
        cand = Candidate.objects.get(number=1)
        self.assertEqual(cand.name, "Alice")
        client.post(self.url, {"id": cand.pk, "name": "Alice R.", "number": 1})
        cand.refresh_from_db()
        self.assertEqual(cand.name, "Alice R.")

    def test_delete_candidate_endpoint(self):
        cand = make_candidate(number=3)
        client = staff_client()
        resp = client.delete(reverse("tabapp:delete_candidate", args=[cand.pk]))
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.json()["ok"])
        self.assertFalse(Candidate.objects.filter(pk=cand.pk).exists())

    def test_duplicate_number_rejected_with_message(self):
        # Regression: a second candidate with an existing number used to 500
        # (IntegrityError on the unique constraint); now it's a friendly error.
        make_candidate(number=1, name="Alex")
        client = staff_client()
        resp = client.post(
            self.url, {"name": "Bea", "number": 1}, follow=True
        )
        self.assertEqual(resp.status_code, 200)
        text = " ".join(str(m) for m in resp.context["messages"])
        self.assertIn("already used", text)
        self.assertFalse(Candidate.objects.filter(name="Bea").exists())

    def test_non_integer_number_rejected(self):
        client = staff_client()
        resp = client.post(self.url, {"name": "Bea", "number": "abc"}, follow=True)
        text = " ".join(str(m) for m in resp.context["messages"])
        self.assertIn("whole number", text)
        self.assertEqual(Candidate.objects.count(), 0)

    def test_delete_requires_staff(self):
        cand = make_candidate(number=3)
        judge_user = make_user(username="jane")
        self.client.force_login(judge_user)
        resp = self.client.post(reverse("tabapp:delete_candidate", args=[cand.pk]))
        self.assertEqual(resp.status_code, 403)
        self.assertTrue(Candidate.objects.filter(pk=cand.pk).exists())

    def test_next_number_context_is_max_plus_one(self):
        make_candidate(number=1, name="Alex")
        make_candidate(number=7, name="Zed")  # max is not the last-inserted row
        resp = staff_client().get(self.url)
        self.assertEqual(resp.context["next_number"], 8)

    def test_next_number_starts_at_one_when_empty(self):
        resp = staff_client().get(self.url)
        self.assertEqual(resp.context["next_number"], 1)

    def test_add_modal_prefills_next_number(self):
        make_candidate(number=5)
        resp = staff_client().get(self.url)
        self.assertContains(
            resp, "document.getElementById('candidate-number').value = '6';"
        )


class AdminRoundsTests(TestCase):
    def setUp(self):
        self.url = reverse("tabapp:admin_rounds")

    def test_create_round_with_judge_assignment(self):
        judge_a = make_judge(name="A", email="a@event.local")
        client = staff_client()
        client.post(
            self.url,
            {"name": "Talent", "max_score": 10, "order": 1, "judge_ids": [judge_a.pk]},
        )
        rnd = Round.objects.get(name="Talent")
        self.assertEqual(list(rnd.judges.all()), [judge_a])

    def test_update_round_resets_assignment(self):
        rnd = make_round(name="Talent")
        old_judge = make_judge(name="Old", email="old@event.local")
        new_judge = make_judge(name="New", email="new@event.local")
        rnd.judges.set([old_judge])
        client = staff_client()
        client.post(
            self.url,
            {"id": rnd.pk, "name": "Talent", "max_score": 10, "order": 1,
             "judge_ids": [new_judge.pk]},
        )
        rnd.refresh_from_db()
        self.assertEqual(list(rnd.judges.all()), [new_judge])

    def test_empty_judge_ids_means_all_judges(self):
        rnd = make_round(name="Talent")
        client = staff_client()
        client.post(
            self.url, {"id": rnd.pk, "name": "Talent", "max_score": 10, "order": 1}
        )
        rnd.refresh_from_db()
        self.assertFalse(rnd.judges.exists())

    def test_staff_linked_judges_hidden_from_picker(self):
        """Admin accounts that keep a Judge identity are not scoring judges."""
        staff_user = make_user(username="boss2", role="admin", is_staff=True)
        staff_judge = make_judge(name="Staffy", email="staffy@event.local", user=staff_user)
        plain_judge = make_judge(name="Plain", email="plain@event.local")  # unlinked stays
        linked_user = make_user(username="realjudge")
        real_judge = make_judge(name="Real", email="real@event.local", user=linked_user)

        resp = staff_client().get(self.url)
        offered = list(resp.context["judges"])
        self.assertNotIn(staff_judge, offered)
        self.assertIn(plain_judge, offered)
        self.assertIn(real_judge, offered)

    def test_crafted_post_cannot_assign_staff_linked_judge(self):
        staff_user = make_user(username="boss2", role="admin", is_staff=True)
        staff_judge = make_judge(name="Staffy", email="staffy@event.local", user=staff_user)
        client = staff_client()
        client.post(
            self.url,
            {"name": "Talent", "max_score": 10, "order": 1, "judge_ids": [staff_judge.pk]},
        )
        rnd = Round.objects.get(name="Talent")
        # The picker no longer offers the staff row, so a hand-crafted POST
        # lands on the same filtered set: nothing assigned.
        self.assertFalse(rnd.judges.exists())

    def test_create_round_stores_min_score(self):
        client = staff_client()
        client.post(
            self.url,
            {"name": "Interview", "max_score": 30, "min_score": 5, "order": 1},
        )
        rnd = Round.objects.get(name="Interview")
        self.assertEqual(rnd.min_score, 5)

    def test_update_round_changes_min_score(self):
        rnd = make_round(name="Talent", max_score=10, min_score=0)
        client = staff_client()
        client.post(
            self.url,
            {"id": rnd.pk, "name": "Talent", "max_score": 10, "min_score": 3, "order": 1},
        )
        rnd.refresh_from_db()
        self.assertEqual(rnd.min_score, 3)

    def test_blank_min_score_defaults_to_zero(self):
        client = staff_client()
        client.post(
            self.url,
            {"name": "Talent", "max_score": 10, "min_score": "", "order": 1},
        )
        self.assertEqual(Round.objects.get(name="Talent").min_score, 0)

    def test_min_above_max_rejected(self):
        client = staff_client()
        resp = client.post(
            self.url,
            {"name": "Talent", "max_score": 10, "min_score": 11, "order": 1},
            follow=True,
        )
        text = " ".join(str(m) for m in resp.context["messages"])
        self.assertIn("cannot exceed max score", text)
        self.assertFalse(Round.objects.filter(name="Talent").exists())

    def test_non_numeric_scores_rejected(self):
        client = staff_client()
        resp = client.post(
            self.url, {"name": "Talent", "max_score": "ten", "order": 1}, follow=True
        )
        text = " ".join(str(m) for m in resp.context["messages"])
        self.assertIn("whole numbers", text)
        self.assertEqual(Round.objects.count(), 0)

    def test_missing_name_rejected(self):
        client = staff_client()
        resp = client.post(
            self.url, {"name": "", "max_score": 10, "order": 1}, follow=True
        )
        text = " ".join(str(m) for m in resp.context["messages"])
        self.assertIn("name is required", text)
        self.assertEqual(Round.objects.count(), 0)

    def test_next_order_context_is_max_plus_one(self):
        make_round(name="Talent", order=1)
        make_round(name="Interview", order=3)
        resp = staff_client().get(self.url)
        self.assertEqual(resp.context["next_order"], 4)

    def test_add_modal_prefills_next_order(self):
        make_round(name="Talent", order=2)
        resp = staff_client().get(self.url)
        self.assertContains(
            resp, "document.getElementById('round-order').value = '3';"
        )

    def test_rounds_json_includes_min_score(self):
        rnd = make_round(name="Talent", max_score=10, min_score=2)
        resp = staff_client().get(self.url)
        entry = resp.context["rounds_json"][str(rnd.pk)]
        self.assertEqual(entry["min_score"], 2)


class ExportResetTests(TestCase):
    def setUp(self):
        self.rounds = seed_five_rounds()
        self.cand = make_candidate(number=1, name="Alice")
        self.judge = make_judge(name="Jane", email="jane@event.local")
        add_score(self.rounds[0], self.cand, self.judge, Decimal("8.5"))
        # The reset view now broadcasts; keep real debounce timers out of the suite.
        patcher = mock.patch("tabapp.views.schedule_broadcast")
        self.broadcast = patcher.start()
        self.addCleanup(patcher.stop)

    def test_export_csv_content_for_staff(self):
        client = staff_client()
        resp = client.get(reverse("tabapp:export_scores"))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp["Content-Type"], "text/csv")
        self.assertIn("attachment", resp["Content-Disposition"])
        body = resp.content.decode()
        lines = body.strip().splitlines()
        self.assertEqual(lines[0], "Candidate,Number,Round,Judge,Score,Created,Edited")
        self.assertTrue(any("Alice" in ln and "8.5" in ln for ln in lines[1:]))

    def test_export_non_staff_redirected(self):
        judge_user = make_user(username="jane")
        self.client.force_login(judge_user)
        resp = self.client.get(reverse("tabapp:export_scores"))
        # Not following the redirect: /board/ itself bounces to login when the board is private.
        self.assertRedirects(resp, reverse("tabapp:board"), fetch_redirect_response=False)

    def test_reset_view_post_wipes_scores_only(self):
        client = staff_client()
        resp = client.post(reverse("tabapp:reset_scores"))
        self.assertRedirects(resp, reverse("tabapp:admin_dashboard"))
        self.assertEqual(Score.objects.count(), 0)
        # Roster/rounds/judges survive a reset.
        self.assertEqual(Candidate.objects.count(), 1)
        self.assertEqual(Round.objects.count(), 5)
        self.assertEqual(Judge.objects.count(), 1)

    def test_reset_view_get_does_not_delete(self):
        client = staff_client()
        resp = client.get(reverse("tabapp:reset_scores"))
        self.assertRedirects(resp, reverse("tabapp:admin_dashboard"))
        self.assertEqual(Score.objects.count(), 1)

    def test_reset_view_broadcasts_zeroed_board(self):
        """A reset fans out immediately so screens don't linger on ghost scores."""
        client = staff_client()
        client.post(reverse("tabapp:reset_scores"))
        self.assertTrue(self.broadcast.called)
        rows = self.broadcast.call_args[0][0]
        # Roster survives a reset, so Alice is still listed — at zero.
        self.assertEqual([r["name"] for r in rows], ["Alice"])
        self.assertTrue(all(r["grand_total"] == 0 for r in rows))

    def test_event_settings_exposes_export_and_confirm_guarded_reset(self):
        client = staff_client()
        resp = client.get(reverse("tabapp:admin_settings"))
        html = resp.content.decode()
        export_url = reverse("tabapp:export_scores")
        reset_url = reverse("tabapp:reset_scores")
        self.assertIn(f'href="{export_url}"', html)
        # Reset is a POST form (never a naked link) with a confirm() guard.
        self.assertIn(f'action="{reset_url}"', html)
        self.assertRegex(html, rf'<form method="post" action="{reset_url}"[^>]*onsubmit="return confirm\(')
        self.assertIn(reverse("tabapp:reset_scores"), html)


class PalettePoisonRenderTests(TestCase):
    """Regression (#7): a poisoned Brand.palette degrades to defaults, never 500s."""

    def test_poisoned_palette_still_renders_login(self):
        # JSONField happily stores any JSON value; simulate the poison directly.
        Brand.objects.update(palette="oops")
        resp = self.client.get(reverse("tabapp:login"))
        self.assertEqual(resp.status_code, 200)
        # Defaults are emitted inline so the page keeps its brand look.
        self.assertContains(resp, "--primary:#111827")


class BrandingTests(TestCase):
    def setUp(self):
        self.brand = Brand.objects.get_or_create(pk=1)[0]
        self.url = reverse("tabapp:admin_settings")

    def test_pageant_info_update_and_public_toggle(self):
        client = staff_client()
        client.post(
            self.url,
            {"pageant_name": "Miss Totolan 2026", "slogan": "Hi!", "board_public": "on"},
        )
        self.brand.refresh_from_db()
        self.assertEqual(self.brand.pageant_name, "Miss Totolan 2026")
        self.assertTrue(self.brand.board_public)

    def test_settings_page_exposes_event_name_form(self):
        """Admins can set the event name from the Event Settings page itself."""
        self.brand.pageant_name = "Miss Totolan 2026"
        self.brand.save()
        resp = staff_client().get(self.url)
        self.assertContains(resp, 'name="pageant_name"')
        self.assertContains(resp, "Miss Totolan 2026")

    def test_blank_event_name_keeps_previous_value(self):
        old = self.brand.pageant_name
        client = staff_client()
        client.post(self.url, {"pageant_name": "   ", "slogan": "  "})
        self.brand.refresh_from_db()
        self.assertEqual(self.brand.pageant_name, old)
        self.assertEqual(self.brand.slogan, "")

    def test_event_name_truncated_to_field_limit(self):
        client = staff_client()
        client.post(self.url, {"pageant_name": "X" * 300})
        self.brand.refresh_from_db()
        self.assertEqual(len(self.brand.pageant_name), 120)

    @override_settings(MEDIA_ROOT=tempfile.mkdtemp(prefix="tabapp_test_media_"))
    def test_upload_background_saves_and_returns_url(self):
        from django.core.files.uploadedfile import SimpleUploadedFile

        client = staff_client()
        upload = SimpleUploadedFile("bg.png", TINY_PNG, content_type="image/png")
        resp = client.post(reverse("tabapp:upload_background"), {"background": upload})
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertTrue(body["ok"])
        self.assertIn("media/", body["url"])

        self.brand.refresh_from_db()
        self.assertTrue(self.brand.background)

    def test_upload_background_guards(self):
        from django.core.files.uploadedfile import SimpleUploadedFile

        url = reverse("tabapp:upload_background")
        # Anonymous -> login redirect.
        self.assertEqual(self.client.post(url).status_code, 302)
        # Non-staff -> 403.
        judge_user = make_user(username="jane")
        self.client.force_login(judge_user)
        self.assertEqual(self.client.post(url).status_code, 403)
        self.assertEqual(self.client.get(url).status_code, 405)
        # Staff but no file -> 400.
        staff = make_user(username="boss2", role="admin", is_staff=True)
        c2 = _new_client()
        c2.force_login(staff)
        self.assertEqual(c2.post(url).status_code, 400)

    @override_settings(MEDIA_ROOT=tempfile.mkdtemp(prefix="tabapp_test_media_"))
    def test_upload_background_rejects_non_image(self):
        from django.core.files.uploadedfile import SimpleUploadedFile

        client = staff_client()
        upload = SimpleUploadedFile("notes.txt", b"not an image", content_type="text/plain")
        resp = client.post(reverse("tabapp:upload_background"), {"background": upload})
        self.assertEqual(resp.status_code, 400)
        self.assertIn("not a valid image", resp.json()["error"])
        self.brand.refresh_from_db()
        self.assertFalse(self.brand.background)

    @override_settings(MEDIA_ROOT=tempfile.mkdtemp(prefix="tabapp_test_media_"))
    def test_upload_background_rejects_oversized_image(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        from tabapp.views import MAX_PHOTO_BYTES

        client = staff_client()
        big = SimpleUploadedFile("big.png", TINY_PNG + b"\0" * MAX_PHOTO_BYTES, content_type="image/png")
        resp = client.post(reverse("tabapp:upload_background"), {"background": big})
        self.assertEqual(resp.status_code, 400)
        self.assertIn("too large", resp.json()["error"])
        self.brand.refresh_from_db()
        self.assertFalse(self.brand.background)

    @override_settings(MEDIA_ROOT=tempfile.mkdtemp(prefix="tabapp_test_media_"))
    def test_logo_upload_rejects_non_image_and_keeps_previous(self):
        from django.core.files.uploadedfile import SimpleUploadedFile

        client = staff_client()
        bad = SimpleUploadedFile("logo.png", b"plain text", content_type="image/png")
        resp = client.post(self.url, {"logo": bad}, follow=True)
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "not a valid image")
        self.brand.refresh_from_db()
        self.assertFalse(self.brand.logo)

    @override_settings(MEDIA_ROOT=tempfile.mkdtemp(prefix="tabapp_test_media_"))
    def test_logo_upload_accepts_valid_image(self):
        from django.core.files.uploadedfile import SimpleUploadedFile

        client = staff_client()
        good = SimpleUploadedFile("logo.png", TINY_PNG, content_type="image/png")
        resp = client.post(self.url, {"logo": good})
        self.assertEqual(resp.status_code, 302)
        self.brand.refresh_from_db()
        self.assertTrue(self.brand.logo)


class DeleteGuardsTests(TestCase):
    def test_delete_judge_removes_linked_user_and_cascades_scores(self):
        rnd = make_round()
        cand = make_candidate()
        user = make_user(username="jane")
        judge = make_judge(name="Jane", email="jane@event.local", user=user)
        add_score(rnd, cand, judge, 8)

        client = staff_client()
        resp = client.delete(reverse("tabapp:delete_judge", args=[judge.pk]))
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.json()["ok"])
        self.assertFalse(Judge.objects.filter(pk=judge.pk).exists())
        self.assertFalse(User.objects.filter(pk=user.pk).exists())
        self.assertEqual(Score.objects.count(), 0)

    def test_delete_round_cascades_scores(self):
        rnd = make_round()
        cand = make_candidate()
        judge = make_judge()
        add_score(rnd, cand, judge, 8)
        client = staff_client()
        client.delete(reverse("tabapp:delete_round", args=[rnd.pk]))
        self.assertEqual(Score.objects.count(), 0)

    def test_delete_endpoints_require_staff(self):
        rnd = make_round()
        cand = make_candidate()
        judge_user = make_user(username="jane")
        self.client.force_login(judge_user)
        for name, args in (
            ("tabapp:delete_judge", (9999,)),
            ("tabapp:delete_candidate", (cand.pk,)),
            ("tabapp:delete_round", (rnd.pk,)),
        ):
            with self.subTest(view=name):
                resp = self.client.post(reverse(name, args=args))
                self.assertEqual(resp.status_code, 403)


class DeleteMethodGuardTests(TestCase):
    """Regression: the delete endpoints answered to *any* method, so a stray
    <img src> or link-prefetch could destroy data for a logged-in admin (and
    CASCADE took the scores with it). Only DELETE is accepted now."""

    def test_only_delete_accepted(self):
        rnd = make_round()
        cand = make_candidate(number=3)
        judge = make_judge()
        client = staff_client()
        endpoints = (
            ("tabapp:delete_judge", judge.pk, Judge),
            ("tabapp:delete_candidate", cand.pk, Candidate),
            ("tabapp:delete_round", rnd.pk, Round),
        )
        for name, pk, model in endpoints:
            url = reverse(name, args=[pk])
            for method in ("get", "post"):
                with self.subTest(view=name, method=method):
                    resp = getattr(client, method)(url)
                    self.assertEqual(resp.status_code, 405)
                    self.assertTrue(model.objects.filter(pk=pk).exists())


class SafeJsonInlineScriptTests(TestCase):
    """Regression: inline JSON on the Rounds page must keep raw quotes.

    Autoescape turning `"` into `&#34;` inside <script> is a JS syntax error
    that silently kills every button handler (edit/lock/delete/add).
    """

    def test_safejson_is_mark_safe_with_raw_quotes(self):
        from django.utils.safestring import SafeString

        from tabapp.templatetags.tabapp_tags import safejson

        out = safejson({"48": {"name": 'Tal"ent', "order": 1}})
        self.assertTrue(isinstance(out, SafeString))
        self.assertIn('"name": "Tal\\"ent"', str(out))  # raw quote survived

    def test_safejson_neutralizes_script_breakout(self):
        from tabapp.templatetags.tabapp_tags import safejson

        out = str(safejson({"desc": "</script><b>x</b> & more"}))
        self.assertNotIn("<", out)  # < > & escaped as \uXXXX (valid JSON)
        self.assertIn("\\u003c/script", out)

    def test_rendered_rounds_page_has_valid_inline_json(self):
        rnd = make_round(name='Talent "Live"', max_score=10, description="a < b & c")
        resp = staff_client().get(reverse("tabapp:admin_rounds"))
        content = resp.content.decode()
        self.assertNotIn("&#34;", content)  # no escaped quotes inside <script>
        self.assertIn('"name": "Talent \\"Live\\""', content)
        self.assertIn("\\u003c", content)  # '<' in description neutralized

    def test_rounds_page_edit_lock_delete_end_to_end(self):
        """The full admin CRUD flow the broken JS was hiding."""
        rnd = make_round(name="Talent", max_score=10)
        client = staff_client()

        # Edit via the modal form's POST (same endpoint the page posts to).
        resp = client.post(
            reverse("tabapp:admin_rounds"),
            {"id": rnd.pk, "name": "Talent v2", "max_score": 12, "order": 2,
             "description": "Updated"},
        )
        self.assertEqual(resp.status_code, 302)
        rnd.refresh_from_db()
        self.assertEqual(rnd.name, "Talent v2")

        # Lock via the finalize endpoint (POST + action).
        resp = client.post(
            reverse("tabapp:finalize_round", args=[rnd.pk]), {"action": "lock"}
        )
        rnd.refresh_from_db()
        self.assertTrue(rnd.finalized)

        # Delete.
        resp = client.delete(reverse("tabapp:delete_round", args=[rnd.pk]))
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(Round.objects.filter(pk=rnd.pk).exists())

class MalformedPkTests(TestCase):
    """M1: a non-integer pk in a POST/JSON payload is a 404, never an uncaught 500."""

    def test_admin_rounds_bad_id_is_404(self):
        client = staff_client()
        resp = client.post(
            reverse("tabapp:admin_rounds"),
            {"id": "not-a-number", "name": "Talent", "max_score": 10, "order": 1},
        )
        self.assertEqual(resp.status_code, 404)

    def test_admin_candidates_bad_id_is_404(self):
        client = staff_client()
        resp = client.post(
            reverse("tabapp:admin_candidates"),
            {"id": "abc", "name": "Alice", "number": "1", "active": "true"},
        )
        self.assertEqual(resp.status_code, 404)

    def test_admin_judges_bad_id_is_404(self):
        client = staff_client()
        resp = client.post(
            reverse("tabapp:admin_judges"),
            {"id": "abc", "name": "Jane", "email": "jane@event.local", "role": "judge"},
        )
        self.assertEqual(resp.status_code, 404)

    def test_admin_settings_theme_bad_id_is_404(self):
        client = staff_client()
        resp = client.post(
            reverse("tabapp:admin_settings"),
            {"theme_action": "apply", "theme_id": "nope"},
        )
        self.assertEqual(resp.status_code, 404)

    def test_score_submit_bad_round_or_candidate_is_404_json(self):
        judge_user = make_user(username="jane")
        make_judge(name="Jane", email="jane@event.local", user=judge_user)
        self.client.force_login(judge_user)
        url = reverse("tabapp:score_submit")
        for payload in (
            {"round": "abc", "candidate": 1, "value": 8},
            {"round": 1, "candidate": "abc", "value": 8},
        ):
            with self.subTest(payload=payload):
                resp = self.client.post(
                    url, data=json.dumps(payload), content_type="application/json"
                )
                self.assertEqual(resp.status_code, 404)
                self.assertIn("error", resp.json())
