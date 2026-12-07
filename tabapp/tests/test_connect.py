"""The public /connect/ page — LAN connection help for judges and screens.

Policy locked down here: the page is reachable by ANY device (anonymous or
logged in) regardless of `Brand.board_public`, because it exposes no
standings or event data — only the server's own address. It must never leak
board/results links, though; those stay behind _standings_open_to().
"""
from django.test import Client, TestCase
from django.urls import reverse

from tabapp.models import Brand

from .helpers import make_user


class ConnectPageTests(TestCase):
    def setUp(self):
        self.brand = Brand.objects.get_or_create(pk=1)[0]

    def test_anonymous_can_access(self):
        resp = Client().get(reverse("tabapp:connect"))
        self.assertEqual(resp.status_code, 200)

    def test_reachable_even_when_board_private(self):
        # Judges need the login URL whether or not the big screen is public.
        self.brand.board_public = False
        self.brand.save()
        self.assertEqual(Client().get(reverse("tabapp:connect")).status_code, 200)

    def test_logged_in_judge_can_access(self):
        judge = make_user(username="judgey", role="judge")
        client = Client()
        client.force_login(judge)
        self.assertEqual(client.get(reverse("tabapp:connect")).status_code, 200)

    def test_shows_the_login_url_for_the_host_used(self):
        resp = Client().get(reverse("tabapp:connect"),
                            headers={"host": "192.168.50.99:2105"})
        self.assertContains(resp, "http://192.168.50.99:2105/login/")

    def test_never_leaks_standings_links(self):
        # Public by design — but standings links must stay gated elsewhere.
        resp = Client().get(reverse("tabapp:connect"))
        self.assertNotContains(resp, 'href="/board/"')
        self.assertNotContains(resp, 'href="/results/"')