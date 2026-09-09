# Ticket #16 — Django test suite

## Context
No automated tests exist. The only verification is a manual e2e script. Before
pageant day, at minimum coverage for scoring math, idempotency, lock guards,
and permission checks should exist so regressions are caught.

## Acceptance criteria
- [ ] `python manage.py test tabapp --keepdb` runs with all tests passing
- [ ] Test covers: score submit, idempotency (duplicate submit), leaderboard math
- [ ] Test covers: round lock blocks scoring (API 400), unlock allows scoring
- [ ] Test covers: non-staff cannot access `/board/` or `/admin/export/`
- [ ] Test covers: staff-only finalize_round permission check
- [ ] Tests use the test database (no pollution of dev DB)
- [ ] CI-ready: tests can run in a clean env with `pip install -r requirements.txt`

## Implementation notes
Create `tabapp/tests.py`:
```python
from django.test import Client, TestCase, override_settings
from django.contrib.auth import get_user_model
from tabapp.models import Round, Candidate, Judge, Score, Brand
from tabapp.services import compute_leaderboard
import json

User = get_user_model()

class ScoringTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user("admin", password="ap", is_staff=True)
        self.admin.role = "admin"; self.admin.save()
        self.ju = User.objects.create_user("judge1", password="jp")
        self.j = Judge.objects.create(name="J1", email="j@x.com", user=self.ju)
        self.cands = [
            Candidate.objects.create(number=i, name=f"C{i}") for i in range(1, 4)
        ]
        self.rounds = [
            Round.objects.create(name=n, max_score=m, order=i)
            for i, (n, m) in enumerate([( "Talent", 10), ("Interview", 30)])
        ]
        self.client = Client()
        self.client.force_login(self.ju)

    def test_submit_and_leaderboard(self):
        r = self.client.post("/score/submit/", json.dumps({
            "round": self.rounds[0].pk, "candidate": self.cands[0].pk, "value": 9
        }), content_type="application/json")
        self.assertEqual(r.status_code, 200)
        lb = compute_leaderboard()
        self.assertTrue(any(x["grand_total"] == 9.0 for x in lb))

    def test_idempotency(self):
        self.client.post("/score/submit/", json.dumps({
            "round": self.rounds[0].pk, "candidate": self.cands[0].pk, "value": 9
        }), content_type="application/json")
        before = Score.objects.count()
        r2 = self.client.post("/score/submit/", json.dumps({
            "round": self.rounds[0].pk, "candidate": self.cands[0].pk, "value": 9
        }), content_type="application/json")
        self.assertEqual(r2.json()["created"], False)
        self.assertEqual(Score.objects.count(), before)

    def test_lock_blocks_submit(self):
        self.rounds[0].finalized = True
        self.rounds[0].save()
        r = self.client.post("/score/submit/", json.dumps({
            "round": self.rounds[0].pk, "candidate": self.cands[0].pk, "value": 5
        }), content_type="application/json")
        self.assertEqual(r.status_code, 400)

    def test_non_staff_cannot_board(self):
        c = Client()
        r = c.get("/board/")
        self.assertIn(r.status_code, [302, 403])

    def test_non_staff_cannot_finalize(self):
        c = Client()
        c.force_login(self.ju)
        r = c.post(f"/round/{self.rounds[0].pk}/finalize/")
        self.assertEqual(r.status_code, 302)  # redirected with error
```

## Files to touch
- `tabapp/tests.py` (new file)
