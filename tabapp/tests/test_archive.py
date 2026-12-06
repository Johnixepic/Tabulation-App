"""archive_event management command — read-only JSON + CSV snapshot."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from django.core.management import call_command
from django.test import TestCase

from .helpers import add_score, make_candidate, make_judge, make_round, make_user


class ArchiveEventTests(TestCase):
    def setUp(self):
        self.rnd = make_round(name="Talent", max_score=10, min_score=2)
        self.judge = make_judge(name="J1")
        add_score(self.rnd, make_candidate(number=3, name="Cleo"), self.judge, 8.5)
        add_score(self.rnd, make_candidate(number=1, name="Ada"), self.judge, 7)

    def _run(self, **opts):
        with TemporaryDirectory() as tmp:
            opts.setdefault("out", tmp)
            call_command("archive_event", **opts)
            files = sorted(Path(tmp).iterdir())
            return [f.read_text() if f.suffix == ".json" else f.read_text() for f in files], files

    def test_writes_json_and_csv_with_all_rows(self):
        texts, files = self._run()
        names = {f.name for f in files}
        self.assertTrue(any(n.startswith("event_") and n.endswith(".json") for n in names))
        self.assertTrue(any(n.startswith("scores_") and n.endswith(".csv") for n in names))

        payload = json.loads(next(t for t, f in zip(texts, files) if f.suffix == ".json"))
        self.assertEqual(len(payload["scores"]), 2)
        self.assertEqual({c["number"] for c in payload["candidates"]}, {1, 3})
        self.assertEqual(payload["rounds"][0]["name"], "Talent")
        self.assertEqual(payload["rounds"][0]["min_score"], 2.0)
        # Leaderboard snapshot matches the live engine (highest average ranks first).
        self.assertEqual([r["rank"] for r in payload["leaderboard"]], [1, 2])
        self.assertEqual(payload["leaderboard"][0]["number"], 3)
        csv_text = next(t for t, f in zip(texts, files) if f.suffix == ".csv")
        self.assertIn("Cleo", csv_text)
        self.assertIn("judge", csv_text.splitlines()[0])

    def test_label_appears_in_file_names(self):
        with TemporaryDirectory() as tmp:
            call_command("archive_event", out=tmp, label="NIGHT 1")
            names = [f.name for f in Path(tmp).iterdir()]
        self.assertTrue(any("night-1" in n for n in names), names)

    def test_empty_database_still_archives(self):
        from tabapp.models import Score
        Score.objects.all().delete()
        with TemporaryDirectory() as tmp:
            call_command("archive_event", out=tmp)
            payload = json.loads(next(Path(tmp).glob("event_*.json")).read_text())
        self.assertEqual(payload["scores"], [])

    def test_command_is_read_only(self):
        from tabapp.models import Score
        before = Score.objects.count()
        with TemporaryDirectory() as tmp:
            call_command("archive_event", out=tmp)
        self.assertEqual(Score.objects.count(), before)