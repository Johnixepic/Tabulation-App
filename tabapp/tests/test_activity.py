"""Score activity feed / audit trail (admin, /manage/activity/)."""
from datetime import timedelta

from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from tabapp.views import ACTIVITY_FEED_LIMIT

from .helpers import add_score, make_candidate, make_judge, make_round, make_user


def staff_client(username="boss"):
    user = make_user(username=username, role="admin", is_staff=True)
    client = Client()
    client.force_login(user)
    return client


class AdminActivityTests(TestCase):
    def test_non_staff_redirected(self):
        user = make_user(username="judgey")
        client = Client()
        client.force_login(user)
        resp = client.get(reverse("tabapp:admin_activity"))
        # Not following the redirect: /board/ itself bounces to login when private.
        self.assertRedirects(resp, reverse("tabapp:board"), fetch_redirect_response=False)

    def test_newest_first_and_edit_flag(self):
        rnd = make_round()
        judge = make_judge(name="J1")
        old = add_score(rnd, make_candidate(number=7, name="Ada"), judge, 5)
        new = add_score(rnd, make_candidate(number=2, name="Bea"), judge, 8)
        # Edit the older entry so its last touch overtakes the newer one.
        old.value = 6
        old.edited_at = new.created_at + timedelta(seconds=1)
        old.save()

        resp = staff_client().get(reverse("tabapp:admin_activity"))
        self.assertEqual(resp.status_code, 200)
        rows = resp.context["rows"]
        self.assertEqual(rows[0]["score"].pk, old.pk)
        self.assertTrue(rows[0]["was_edited"])
        self.assertEqual(rows[1]["score"].pk, new.pk)
        self.assertFalse(rows[1]["was_edited"])
        # Rendered page shows the details a steward needs for a dispute.
        self.assertContains(resp, "Ada")
        self.assertContains(resp, "edited")

    def test_feed_capped_at_limit(self):
        rnd = make_round()
        judge = make_judge(name="J1")
        for i in range(ACTIVITY_FEED_LIMIT + 2):
            add_score(rnd, make_candidate(number=i + 1, name=f"C{i}"), judge, 5)

        resp = staff_client().get(reverse("tabapp:admin_activity"))
        self.assertEqual(len(resp.context["rows"]), ACTIVITY_FEED_LIMIT)
        self.assertEqual(resp.context["total"], ACTIVITY_FEED_LIMIT + 2)

    def test_empty_state(self):
        resp = staff_client().get(reverse("tabapp:admin_activity"))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "No scores recorded yet")