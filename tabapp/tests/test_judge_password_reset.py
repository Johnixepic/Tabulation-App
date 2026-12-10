"""Admin judge password recovery (the "unhide the password" request).

Passwords are stored one-way hashed, so the current one can never be shown
to anyone. The shipped equivalent: staff resets a judge's password — typed
or auto-generated when left blank — and a generated one is shown exactly
once in the success message so it can be handed over.
"""
import re

from django.contrib.auth import authenticate
from django.contrib.auth.password_validation import validate_password
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from tabapp.views import generate_password

from .helpers import make_judge, make_user


class JudgePasswordResetTests(TestCase):
    def setUp(self):
        self.admin = make_user(username="admin", role="admin", is_staff=True)
        self.judge_user = make_user(username="judgetwo", password="judge123")
        self.judge = make_judge(name="Judge Two", user=self.judge_user)
        self.url = reverse("tabapp:reset_judge_password", args=[self.judge.id])

    def test_typed_password_resets_and_locks_out_old(self):
        self.client.force_login(self.admin)
        body = self.client.post(self.url, {"password": "newpass99"}, follow=True).content.decode()
        self.assertIn("Password updated for Judge Two", body)
        # A typed password is never echoed back into the page.
        self.assertNotIn("newpass99", body)
        self.assertIsNotNone(authenticate(username="judgetwo", password="newpass99"))
        self.assertIsNone(authenticate(username="judgetwo", password="judge123"))

    def test_blank_password_generates_one_shown_once(self):
        self.client.force_login(self.admin)
        body = self.client.post(self.url, {"password": ""}, follow=True).content.decode()
        # The generated password appears exactly once, in the success message.
        match = re.search(
            r'message-success">\s*New password for Judge Two \(judgetwo\): (\S+) —', body
        )
        self.assertIsNotNone(match, "generated-password success message not found")
        generated = match.group(1)
        self.assertEqual(body.count(generated), 1)
        self.assertIsNotNone(authenticate(username="judgetwo", password=generated))
        self.assertIsNone(authenticate(username="judgetwo", password="judge123"))

    def test_non_staff_blocked_and_password_untouched(self):
        other = make_user(username="judgeone", password="judge123")
        self.client.force_login(other)
        resp = self.client.post(self.url, {"password": "hijack99"}, follow=True)
        self.assertIsNone(authenticate(username="judgetwo", password="hijack99"))
        # Redirect chain: reset -> board (judge blocked) -> score home, which
        # still carries our "Staff only." flash.
        body = resp.content.decode()
        self.assertIn("Staff only.", body)

    def test_weak_password_rejected(self):
        self.client.force_login(self.admin)
        body = self.client.post(self.url, {"password": "123"}, follow=True).content.decode()
        self.assertIn("Cannot set that password", body)
        # The old password still works: nothing was changed.
        self.assertIsNotNone(authenticate(username="judgetwo", password="judge123"))

    def test_judge_without_linked_account_handled(self):
        orphan = make_judge(name="Orphan Judge", user=None)
        self.client.force_login(self.admin)
        url = reverse("tabapp:reset_judge_password", args=[orphan.id])
        body = self.client.post(url, {"password": ""}, follow=True).content.decode()
        self.assertIn("no linked login account", body)

    def test_get_does_not_reset(self):
        self.client.force_login(self.admin)
        resp = self.client.get(self.url)
        self.assertEqual(resp.status_code, 302)
        self.assertIsNotNone(authenticate(username="judgetwo", password="judge123"))


class GeneratePasswordTests(SimpleTestCase):
    def test_readable_format_and_randomness(self):
        samples = [generate_password() for _ in range(20)]
        for pw in samples:
            # 3 syllables (consonant+vowel) + 2 digits, no ambiguous glyphs.
            self.assertRegex(pw, r"^[bcdfghjklmnpqrstvwxyz][aeiou]"
                                 r"[bcdfghjklmnpqrstvwxyz][aeiou]"
                                 r"[bcdfghjklmnpqrstvwxyz][aeiou][2-9]{2}$")
        self.assertEqual(len(set(samples)), 20)

    def test_generated_password_passes_django_validation(self):
        validate_password(generate_password())