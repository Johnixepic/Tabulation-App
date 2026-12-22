"""Multiple admin accounts.

The account page (``/manage/judges/``) carries a Role selector: an account
created with role Admin gets ``role="admin"`` + ``is_staff=True`` (never a
superuser) and full staff access, so an event can run with as many operators
as it needs. Covers creation/promotion/demotion, the self-lockout guards
(can't change your own role, can't delete your own account), unrecognized
role values falling back to judge, and login routing for either staff flag.
"""
from unittest import mock

from django.db.utils import IntegrityError
from django.test import TestCase
from django.urls import reverse

from tabapp.models import Judge, User

from .helpers import make_judge, make_user


def _new_client():
    from django.test import Client

    return Client()


def staff_client(username="boss"):
    user = make_user(username=username, role="admin", is_staff=True)
    client = _new_client()
    client.force_login(user)
    return client


class AdminRoleTests(TestCase):
    url = None

    def setUp(self):
        self.url = reverse("tabapp:admin_judges")

    # --- creation -----------------------------------------------------------

    def test_page_offers_the_role_selector(self):
        resp = staff_client().get(self.url)
        self.assertContains(resp, 'name="role"')
        self.assertContains(resp, "Admin — full staff control")

    def test_create_admin_gets_working_staff_login(self):
        """Role Admin on the form produces a second full operator."""
        staff_client().post(
            self.url,
            {
                "name": "Second Operator",
                "email": "op2@event.local",
                "username": "admin2",
                "password": "staffpass-99",
                "role": "admin",
            },
        )
        user = User.objects.get(username="admin2")
        self.assertEqual(user.role, User.ROLE_ADMIN)
        self.assertTrue(user.is_staff)
        self.assertFalse(user.is_superuser)  # least privilege: no console access
        # The login works and reaches staff screens.
        fresh = _new_client()
        self.assertTrue(fresh.login(username="admin2", password="staffpass-99"))
        self.assertEqual(fresh.get(reverse("tabapp:admin_dashboard")).status_code, 200)

    def test_create_defaults_to_judge(self):
        """No role field (or an empty one) keeps the classic judge account."""
        staff_client().post(
            self.url,
            {"name": "Jane Doe", "email": "jane@event.local", "password": "judge123"},
        )
        user = User.objects.get(username="jane@event.local")
        self.assertEqual(user.role, User.ROLE_JUDGE)
        self.assertFalse(user.is_staff)

    def test_failed_link_creation_leaves_no_orphan_account(self):
        """Regression: creating the login account and its Judge row was not one
        transaction; a failure between them orphaned an account no page could
        manage. Both writes now share a transaction — a failed save rolls the
        account back too."""
        with mock.patch.object(
            Judge.objects, "create", side_effect=IntegrityError("boom")
        ):
            resp = staff_client().post(
                self.url,
                {
                    "name": "Ghost",
                    "email": "ghost@event.local",
                    "username": "ghost",
                    "password": "phantom-pass-1",
                },
            )
        self.assertEqual(resp.status_code, 302)
        self.assertFalse(User.objects.filter(username="ghost").exists())
        self.assertFalse(Judge.objects.filter(email="ghost@event.local").exists())

    def test_unrecognized_role_falls_back_to_judge(self):
        """A crafted role value can't invent privileges — only 'admin' counts."""
        staff_client().post(
            self.url,
            {
                "name": "Sneaky",
                "email": "sneaky@event.local",
                "password": "judge123",
                "role": "superuser",
            },
        )
        user = User.objects.get(username="sneaky@event.local")
        self.assertEqual(user.role, User.ROLE_JUDGE)
        self.assertFalse(user.is_staff)

    def test_admin_row_shows_the_admin_pill(self):
        client = staff_client()
        client.post(
            self.url,
            {
                "name": "Second Operator",
                "email": "op2@event.local",
                "password": "staffpass-99",
                "role": "admin",
            },
        )
        resp = client.get(self.url)
        self.assertContains(resp, '<span class="pill on">Admin</span>')

    # --- promotion / demotion -------------------------------------------------

    def test_promote_judge_to_admin(self):
        judge = make_judge(
            name="Promotable", email="p@event.local", user=make_user(username="promotable")
        )
        staff_client().post(
            self.url,
            {"id": judge.pk, "name": "Promotable", "email": "p@event.local", "role": "admin"},
        )
        judge.user.refresh_from_db()
        self.assertEqual(judge.user.role, User.ROLE_ADMIN)
        self.assertTrue(judge.user.is_staff)

    def test_demote_admin_to_judge(self):
        judge = make_judge(
            name="Demotable",
            email="d@event.local",
            user=make_user(username="demotable", role="admin", is_staff=True),
        )
        staff_client().post(
            self.url,
            {"id": judge.pk, "name": "Demotable", "email": "d@event.local", "role": "judge"},
        )
        judge.user.refresh_from_db()
        self.assertEqual(judge.user.role, User.ROLE_JUDGE)
        self.assertFalse(judge.user.is_staff)

    # --- self-lockout guards ----------------------------------------------------

    def test_cannot_change_own_role(self):
        """An operator editing their own account may fix name/password, but a
        role change is refused — otherwise they could demote themselves out of
        staff mid-event."""
        me = make_user(username="selfadmin", role="admin", is_staff=True)
        judge = make_judge(name="Self", email="self@event.local", user=me)
        client = _new_client()
        client.force_login(me)
        resp = client.post(
            self.url,
            {"id": judge.pk, "name": "Self", "email": "self@event.local", "role": "judge"},
            follow=True,
        )
        text = " ".join(str(m) for m in resp.context["messages"])
        self.assertIn("cannot change your own role", text)
        me.refresh_from_db()
        self.assertEqual(me.role, User.ROLE_ADMIN)
        self.assertTrue(me.is_staff)

    def test_cannot_delete_own_account(self):
        me = make_user(username="selfadmin2", role="admin", is_staff=True)
        judge = make_judge(name="Self", email="self2@event.local", user=me)
        client = _new_client()
        client.force_login(me)
        resp = client.delete(reverse("tabapp:delete_judge", args=[judge.pk]))
        self.assertEqual(resp.status_code, 403)
        self.assertTrue(User.objects.filter(pk=me.pk).exists())

    def test_cannot_delete_superuser_account(self):
        """The root admin is recovered via console/CLI, never deleted here."""
        root = make_user(
            username="rootadmin", role="admin", is_staff=True, password="x"
        )
        root.is_superuser = True
        root.save()
        judge = make_judge(name="Root", email="root@event.local", user=root)
        resp = staff_client().delete(reverse("tabapp:delete_judge", args=[judge.pk]))
        self.assertEqual(resp.status_code, 403)
        self.assertTrue(User.objects.filter(pk=root.pk).exists())

    # --- login routing -----------------------------------------------------------

    def test_admin_login_lands_on_board(self):
        client = staff_client()
        client.post(
            self.url,
            {
                "name": "Second Operator",
                "email": "op2@event.local",
                "password": "staffpass-99",
                "role": "admin",
            },
        )
        fresh = _new_client()
        resp = fresh.post(
            reverse("tabapp:login"),
            {"username": "op2@event.local", "password": "staffpass-99"},
        )
        self.assertEqual(resp.status_code, 302)
        self.assertIn(reverse("tabapp:board"), resp["Location"])

    def test_staff_flag_without_admin_role_still_lands_on_board(self):
        """Routing accepts either flag: an is_staff account (e.g. flipped via
        the console) must not dead-end on the judge scoring screen."""
        make_user(username="oddstaff", role="judge", is_staff=True)
        fresh = _new_client()
        resp = fresh.post(
            reverse("tabapp:login"),
            {"username": "oddstaff", "password": "judge123"},
        )
        self.assertEqual(resp.status_code, 302)
        self.assertIn(reverse("tabapp:board"), resp["Location"])

    def test_judge_login_still_lands_on_scoring(self):
        make_user(username="plainjudge")
        fresh = _new_client()
        resp = fresh.post(
            reverse("tabapp:login"),
            {"username": "plainjudge", "password": "judge123"},
        )
        self.assertEqual(resp.status_code, 302)
        self.assertIn(reverse("tabapp:score_home"), resp["Location"])

    # --- unlinked entries (no login account) ---------------------------------

    def test_edit_unlinked_entry_creates_login_with_chosen_role(self):
        """Regression: editing a Judge row with no linked user silently dropped
        the role pick — name/email saved, role ignored, no error. The save must
        now create the login account with the chosen role."""
        judge = make_judge(name="John Aris", email="john@event.local")  # no user
        staff_client().post(
            self.url,
            {
                "id": judge.pk,
                "name": "John Aris",
                "email": "john@event.local",
                "username": "john",
                "password": "newpass-42",
                "role": "admin",
            },
        )
        judge.refresh_from_db()
        self.assertIsNotNone(judge.user)
        self.assertEqual(judge.user.username, "john")
        self.assertEqual(judge.user.role, User.ROLE_ADMIN)
        self.assertTrue(judge.user.is_staff)
        # The new account can actually log in and reach staff screens.
        fresh = _new_client()
        self.assertTrue(fresh.login(username="john", password="newpass-42"))
        self.assertEqual(fresh.get(reverse("tabapp:admin_dashboard")).status_code, 200)

    def test_edit_unlinked_entry_without_password_is_rejected(self):
        """Granting Admin to an entry with no account is refused with a clear
        message instead of silently discarding the role change."""
        judge = make_judge(name="No Login", email="nologin@event.local")
        resp = staff_client().post(
            self.url,
            {
                "id": judge.pk,
                "name": "Renamed",
                "email": "nologin@event.local",
                "role": "admin",
            },
            follow=True,
        )
        text = " ".join(str(m) for m in resp.context["messages"])
        self.assertIn("no login account yet", text)
        judge.refresh_from_db()
        self.assertIsNone(judge.user)
        self.assertEqual(judge.name, "No Login")  # nothing was changed

    def test_edit_unlinked_entry_with_password_links_judge_account(self):
        """A password on an unlinked row creates a linked (non-staff) login;
        name/email edits without one still save and leave the row unlinked."""
        judge = make_judge(name="Link Me", email="link@event.local")
        staff_client().post(
            self.url,
            {
                "id": judge.pk,
                "name": "Link Me",
                "email": "link@event.local",
                "username": "linkme",
                "password": "linkpass-7",
            },
        )
        judge.refresh_from_db()
        self.assertIsNotNone(judge.user)
        self.assertEqual(judge.user.username, "linkme")
        self.assertEqual(judge.user.role, User.ROLE_JUDGE)
        self.assertFalse(judge.user.is_staff)

    def test_unlinked_entry_shows_no_login_pill(self):
        """The table flags entries that have no login account, so a role pick
        that needs a password is visible before editing."""
        make_judge(name="Ghost", email="ghost@event.local")
        resp = staff_client().get(self.url)
        self.assertContains(resp, "No login")