from django.test import Client, TestCase
from django.urls import reverse

from .helpers import make_user


def staff_client(username="boss"):
    user = make_user(username=username, role="admin", is_staff=True)
    client = Client()
    client.force_login(user)
    return client


class TableSortIncludeTests(TestCase):
    """tablesort.js must ship on every page that renders a table.

    The sorting itself is client-side (no server surface), so the contract we
    can test here is that base.html includes the module for both staff and
    judge screens, and that the candidates screen no longer exposes email.
    """

    def test_staff_pages_include_tablesort(self):
        client = staff_client()
        for name in ("admin_dashboard", "admin_candidates", "admin_judges",
                     "admin_rounds", "admin_progress", "admin_activity"):
            resp = client.get(reverse("tabapp:" + name))
            self.assertContains(resp, "tablesort.js", msg_prefix=name)

    def test_board_page_includes_tablesort(self):
        # The live board re-renders over WebSocket; the module must be present
        # so an active sort survives each push. Staff may always view /board/.
        client = staff_client()
        resp = client.get(reverse("tabapp:board"))
        self.assertContains(resp, "tablesort.js")

    def test_candidates_screen_has_no_email_field(self):
        client = staff_client()
        resp = client.get(reverse("tabapp:admin_candidates"))
        self.assertContains(resp, "tablesort.js")
        self.assertNotIn("candidate-email", resp.content.decode())
        self.assertNotIn("<th>Email</th>", resp.content.decode())