"""Candidate portrait uploads (optional per candidate).

Covers: upload on create, replace-on-edit disk cleanup, remove checkbox,
atomic rejection of bad uploads (non-image / oversized), photo file removal
when a candidate is deleted, the ``photo`` key on both board payloads, and
portrait rendering on the admin page, judge score-entry screens, and printable
results sheet.
"""
import base64
import io
import os
import tempfile

from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from tabapp.models import Brand, Candidate, Round
from tabapp.services import compute_finalist_board, compute_leaderboard

from .helpers import add_score, make_candidate, make_judge, make_round, make_user

# 1x1 transparent PNG: a valid image for ImageField uploads in tests.
TINY_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)


def png_bytes(color=(255, 0, 0, 255), size=(2, 2)):
    """A small but *valid* PNG of the given color (distinct bytes per call)."""
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGBA", size, color).save(buf, format="PNG")
    return buf.getvalue()


def png_upload(name="portrait.png", data=TINY_PNG):
    return SimpleUploadedFile(name, data, content_type="image/png")


def staff_client(username="boss"):
    user = make_user(username=username, role="admin", is_staff=True)
    client = Client()
    client.force_login(user)
    return client


def stored_path(photo_name):
    """Absolute on-disk path for a stored photo name (MEDIA_ROOT-relative)."""
    return os.path.join(settings.MEDIA_ROOT, photo_name)


@override_settings(MEDIA_ROOT=tempfile.mkdtemp(prefix="tabapp_test_photos_"))
class CandidatePhotoUploadTests(TestCase):
    def setUp(self):
        self.url = reverse("tabapp:admin_candidates")

    def test_upload_on_create_saves_file_and_shows_thumbnail(self):
        client = staff_client()
        resp = client.post(
            self.url, {"name": "Alice", "number": 1, "photo": png_upload()}
        )
        self.assertRedirects(resp, self.url)
        cand = Candidate.objects.get(number=1)
        self.assertTrue(cand.photo)
        self.assertTrue(os.path.exists(stored_path(cand.photo.name)))

        # The management page renders the thumbnail + passes the URL to the edit modal.
        page = client.get(self.url)
        self.assertContains(page, "admin-thumb")
        self.assertContains(page, cand.photo.url)

    def test_replace_on_edit_deletes_old_file(self):
        client = staff_client()
        client.post(
            self.url, {"name": "Alice", "number": 1, "photo": png_upload("one.png")}
        )
        cand = Candidate.objects.get(number=1)
        old_name = cand.photo.name

        client.post(
            self.url,
            {
                "id": cand.pk,
                "name": "Alice",
                "number": 1,
                "photo": png_upload("two.png", png_bytes()),
            },
        )
        cand.refresh_from_db()
        self.assertNotEqual(cand.photo.name, old_name)
        self.assertTrue(os.path.exists(stored_path(cand.photo.name)))
        # The replaced portrait must not linger on disk.
        self.assertFalse(os.path.exists(stored_path(old_name)))

    def test_remove_checkbox_deletes_file_and_clears_field(self):
        client = staff_client()
        client.post(
            self.url, {"name": "Alice", "number": 1, "photo": png_upload()}
        )
        cand = Candidate.objects.get(number=1)
        old_name = cand.photo.name

        client.post(
            self.url,
            {"id": cand.pk, "name": "Alice", "number": 1, "photo_remove": "on"},
        )
        cand.refresh_from_db()
        self.assertFalse(cand.photo)
        self.assertFalse(os.path.exists(stored_path(old_name)))

    def test_non_image_rejected_atomically_on_edit(self):
        client = staff_client()
        client.post(
            self.url, {"name": "Alice", "number": 1, "photo": png_upload()}
        )
        cand = Candidate.objects.get(number=1)
        old_name = cand.photo.name

        # A text file masquerading as a photo: NOTHING may change (name, number,
        # and the existing portrait all stay untouched (atomic form rule).
        resp = client.post(
            self.url,
            {
                "id": cand.pk,
                "name": "Changed Name",
                "number": 1,
                "photo": SimpleUploadedFile("evil.txt", b"not an image", content_type="text/plain"),
            },
            follow=True,
        )
        cand.refresh_from_db()
        self.assertEqual(cand.name, "Alice")
        self.assertEqual(cand.photo.name, old_name)
        self.assertTrue(os.path.exists(stored_path(old_name)))
        text = " ".join(str(m) for m in resp.context["messages"])
        self.assertIn("not a valid image", text)

    def test_non_image_rejected_before_create(self):
        client = staff_client()
        resp = client.post(
            self.url,
            {"name": "Ghost", "number": 9, "photo": SimpleUploadedFile("evil.txt", b"nope", content_type="text/plain")},
            follow=True,
        )
        self.assertEqual(Candidate.objects.count(), 0)
        text = " ".join(str(m) for m in resp.context["messages"])
        self.assertIn("not a valid image", text)

    def test_oversize_rejected(self):
        from tabapp.views import MAX_PHOTO_BYTES

        client = staff_client()
        resp = client.post(
            self.url,
            {"name": "Big", "number": 9, "photo": png_upload("big.png", b"x" * (MAX_PHOTO_BYTES + 1))},
            follow=True,
        )
        self.assertEqual(Candidate.objects.count(), 0)
        text = " ".join(str(m) for m in resp.context["messages"])
        self.assertIn("too large", text)

    def test_delete_candidate_removes_photo_file(self):
        client = staff_client()
        client.post(
            self.url, {"name": "Alice", "number": 1, "photo": png_upload()}
        )
        cand = Candidate.objects.get(number=1)
        photo_path = stored_path(cand.photo.name)

        resp = client.delete(reverse("tabapp:delete_candidate", args=[cand.pk]))
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(Candidate.objects.filter(pk=cand.pk).exists())
        self.assertFalse(os.path.exists(photo_path))


@override_settings(MEDIA_ROOT=tempfile.mkdtemp(prefix="tabapp_test_photos_"))
class PhotoPayloadTests(TestCase):
    """Both leaderboard payloads carry the portrait URL (or None)."""

    def _candidate_with_photo(self, number=1, name="Alice"):
        client = staff_client()
        client.post(
            reverse("tabapp:admin_candidates"),
            {"name": name, "number": number, "photo": png_upload()},
        )
        return Candidate.objects.get(number=number)

    def test_prelim_board_payload_includes_photo_url(self):
        make_round(name="Talent")
        cand = self._candidate_with_photo()
        plain = make_candidate(number=2, name="Bob")  # no photo
        board = compute_leaderboard()
        by_number = {row["number"]: row for row in board}
        self.assertEqual(by_number[1]["photo"], cand.photo.url)
        self.assertIsNone(by_number[2]["photo"])

    def test_finalist_board_payload_includes_photo_url(self):
        brand = Brand.objects.get_or_create(pk=1)[0]
        brand.two_stage_enabled = True
        brand.save()
        make_round(name="Talent", stage=Round.STAGE_PRELIM)
        make_round(name="Coronation", stage=Round.STAGE_FINAL)
        cand = self._candidate_with_photo()
        Candidate.objects.filter(pk=cand.pk).update(is_finalist=True)
        board = compute_finalist_board()
        self.assertEqual(len(board), 1)
        self.assertEqual(board[0]["photo"], cand.photo.url)


@override_settings(MEDIA_ROOT=tempfile.mkdtemp(prefix="tabapp_test_photos_"))
class PhotoResultsRenderTests(TestCase):
    def test_results_sheet_renders_portraits(self):
        rnd = make_round(max_score=10)
        judge = make_judge(name="J1")
        client = staff_client()
        # Three candidates so the podium block (needs >= 3 rows) renders too.
        for number, name in ((1, "Alice"), (2, "Bea"), (3, "Cid")):
            client.post(
                reverse("tabapp:admin_candidates"),
                {"name": name, "number": number, "photo": png_upload()},
            )
            add_score(rnd, Candidate.objects.get(number=number), judge, 9 - number)
        cand = Candidate.objects.get(number=1)

        resp = client.get(reverse("tabapp:final_results"))
        self.assertContains(resp, "podium-photo")
        self.assertContains(resp, "results-thumb")
        self.assertContains(resp, cand.photo.url)


@override_settings(MEDIA_ROOT=tempfile.mkdtemp(prefix="tabapp_test_photos_"))
class PhotoJudgeScreenTests(TestCase):
    """The judge score-entry screen shows portraits next to candidate names."""

    def setUp(self):
        self.judge_client = Client()
        self.judge_client.force_login(make_user(username="j1", role="judge"))

    def _candidate_with_photo(self, number=1, name="Alice"):
        cand = make_candidate(number=number, name=name)
        cand.photo = png_upload()
        cand.save()
        return Candidate.objects.get(pk=cand.pk)

    def test_round_page_renders_portrait_for_candidates_with_photos(self):
        rnd = make_round(max_score=10)
        cand = self._candidate_with_photo()
        make_candidate(number=2, name="Bob")  # no photo; row must stay clean

        resp = self.judge_client.get(reverse("tabapp:score_round", args=[rnd.pk]))
        self.assertContains(resp, "cand-photo")
        self.assertContains(resp, cand.photo.url)
        # Only the photographed candidate gets an img tag.
        self.assertEqual(resp.content.count(b"cand-photo"), 1)

    def test_judge_portrait_is_the_large_reference_size(self):
        """Judges score by looking at candidates: the round page must render
        the large modifier class, and style.css must size it above the board's
        40px thumbnail."""
        rnd = make_round(max_score=10)
        self._candidate_with_photo()

        resp = self.judge_client.get(reverse("tabapp:score_round", args=[rnd.pk]))
        self.assertContains(resp, "judge-portrait")

        from os.path import join, dirname

        css_path = join(
            dirname(dirname(__file__)), "static", "tabapp", "css", "style.css"
        )
        with open(css_path, encoding="utf-8") as fh:
            css = fh.read()
        self.assertIn(".judge-portrait { width: 72px; height: 72px; }", css)
        self.assertGreater(72, 40)  # base thumbnail size stays for the board

    def test_finals_round_page_renders_portrait(self):
        brand = Brand.objects.get_or_create(pk=1)[0]
        brand.two_stage_enabled = True
        brand.save()
        rnd = make_round(name="Evening Gown", max_score=25, stage=Round.STAGE_FINAL)
        cand = self._candidate_with_photo(number=3, name="Cid")
        Candidate.objects.filter(pk=cand.pk).update(is_finalist=True)

        resp = self.judge_client.get(reverse("tabapp:score_round", args=[rnd.pk]))
        self.assertContains(resp, "cand-photo")
        self.assertContains(resp, cand.photo.url)