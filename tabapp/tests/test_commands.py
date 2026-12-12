"""Management command tests: seed_event and reset_scores."""
import tempfile
from pathlib import Path

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase

from tabapp.models import Brand, Candidate, Judge, Round, Score, User
from tabapp.management.commands.seed_event import DEFAULT_JUDGE_PASSWORD, slug_email

from .helpers import add_score, make_candidate, make_judge, make_round


class SlugEmailTests(TestCase):
    def test_basic_slug(self):
        self.assertEqual(slug_email("Juan Dela Cruz", set()), "juan.dela.cruz@event.local")

    def test_collides_get_numeric_suffix(self):
        taken = {"juan.dela.cruz@event.local"}
        self.assertEqual(slug_email("Juan Dela Cruz", taken), "juan.dela.cruz2@event.local")

    def test_non_ascii_names_are_stripped(self):
        email = slug_email("Úrsula !!", set())
        self.assertTrue(email.endswith("@event.local"))
        self.assertNotIn("ú", email)


class SeedEventTests(TestCase):
    def run_seed(self, **opts):
        out = []
        call_command("seed_event", stdout=out, **opts)
        return "\n".join(out)

    def test_full_seed_creates_rounds_candidates_judges_brand(self):
        self.run_seed(
            pageant="Miss Totolan 2026",
            candidates="1=Alice Santos;2=Bea Cruz",
            judges="Juan Dela Cruz;Ana Reyes",
        )
        # Five workbook rounds, in order, with the right max scores.
        rounds = list(Round.objects.order_by("order"))
        self.assertEqual(
            [(r.name, r.max_score) for r in rounds],
            [
                ("Production Number", 10),
                ("Talent", 10),
                ("Interview", 30),
                ("Swimsuit", 25),
                ("Evening Gown", 25),
            ],
        )
        self.assertEqual([r.order for r in rounds], [1, 2, 3, 4, 5])

        self.assertEqual(
            [(c.number, c.name) for c in Candidate.objects.order_by("number")],
            [(1, "Alice Santos"), (2, "Bea Cruz")],
        )

        judges = list(Judge.objects.order_by("email"))
        self.assertEqual([j.email for j in judges], ["ana.reyes@event.local", "juan.dela.cruz@event.local"])
        for judge in judges:
            user = judge.user
            self.assertIsNotNone(user, "every seeded judge gets a login")
            self.assertEqual(user.role, User.ROLE_JUDGE)
            self.assertFalse(user.is_staff)
            self.assertTrue(user.check_password(DEFAULT_JUDGE_PASSWORD))

        brand = Brand.objects.get(pk=1)
        self.assertEqual(brand.pageant_name, "Miss Totolan 2026")

    def test_duplicate_judge_names_get_distinct_emails(self):
        self.run_seed(judges="Juan;Juan")
        emails = set(Judge.objects.values_list("email", flat=True))
        self.assertEqual(emails, {"juan@event.local", "juan2@event.local"})

    def test_roster_file_parsing_skips_comments_and_blanks(self):
        with tempfile.NamedTemporaryFile(
            "w", suffix=".txt", delete=False, encoding="utf-8"
        ) as fh:
            fh.write("# event roster\n\n1,Alice Santos\n2,Bea Cruz\n")
            path = fh.name
        self.run_seed(file=path)
        self.assertEqual(Candidate.objects.count(), 2)
        self.assertEqual(Candidate.objects.get(number=2).name, "Bea Cruz")
        Path(path).unlink()

    def test_rounds_file_override(self):
        with tempfile.NamedTemporaryFile(
            "w", suffix=".txt", delete=False, encoding="utf-8"
        ) as fh:
            fh.write("Fun Round,50\nDance,40\n")
            path = fh.name
        self.run_seed(rounds_file=path)
        rounds = list(Round.objects.order_by("order"))
        self.assertEqual([(r.name, int(r.max_score)) for r in rounds], [("Fun Round", 50), ("Dance", 40)])
        Path(path).unlink()

    def test_refuses_to_seed_over_live_scores(self):
        rnd, cand, judge = make_round(), make_candidate(), make_judge()
        add_score(rnd, cand, judge, 8)
        with self.assertRaises(CommandError) as ctx:
            call_command("seed_event", candidates="1=Alice")
        self.assertIn("Scores already exist", str(ctx.exception))
        # Nothing was added by the refused run.
        self.assertEqual(Round.objects.count(), 1)
        self.assertEqual(Score.objects.count(), 1)

    def test_bad_candidates_entry_raises(self):
        for bad in ("Alice", "x=Alice", "1="):
            with self.subTest(entry=bad), self.assertRaises(CommandError):
                call_command("seed_event", candidates=bad)

    def test_bad_roster_line_raises(self):
        with tempfile.NamedTemporaryFile(
            "w", suffix=".txt", delete=False, encoding="utf-8"
        ) as fh:
            fh.write("not-a-number,Alice\n")
            path = fh.name
        with self.assertRaises(CommandError):
            call_command("seed_event", file=path)
        Path(path).unlink()

    def test_bad_rounds_file_raises(self):
        with tempfile.NamedTemporaryFile(
            "w", suffix=".txt", delete=False, encoding="utf-8"
        ) as fh:
            fh.write("# only comments\n")
            path = fh.name
        with self.assertRaises(CommandError):
            call_command("seed_event", rounds_file=path)
        Path(path).unlink()

    def test_roster_file_rejects_empty_name(self):
        # Same contract as --candidates: a blank name is refused, loudly.
        with tempfile.NamedTemporaryFile(
            "w", suffix=".txt", delete=False, encoding="utf-8"
        ) as fh:
            fh.write("5,\n")
            path = fh.name
        with self.assertRaises(CommandError) as ctx:
            call_command("seed_event", file=path)
        self.assertIn("empty name", str(ctx.exception))
        self.assertEqual(Candidate.objects.count(), 0)
        Path(path).unlink()

    def test_rounds_file_rejects_non_positive_max(self):
        # A zero cap would make the round unscoreable; refuse at setup time.
        with tempfile.NamedTemporaryFile(
            "w", suffix=".txt", delete=False, encoding="utf-8"
        ) as fh:
            fh.write("Talent,0\n")
            path = fh.name
        with self.assertRaises(CommandError) as ctx:
            call_command("seed_event", rounds_file=path)
        self.assertIn("must be positive", str(ctx.exception))
        # Atomic handler: nothing partial lands.
        self.assertEqual(Round.objects.count(), 0)
        Path(path).unlink()

    def test_rounds_file_rejects_duplicate_names(self):
        # Two lines with one name would silently collapse via get_or_create.
        with tempfile.NamedTemporaryFile(
            "w", suffix=".txt", delete=False, encoding="utf-8"
        ) as fh:
            fh.write("Talent,10\nTalent,20\n")
            path = fh.name
        with self.assertRaises(CommandError) as ctx:
            call_command("seed_event", rounds_file=path)
        self.assertIn("duplicate round name", str(ctx.exception))
        self.assertEqual(Round.objects.count(), 0)
        Path(path).unlink()

    def test_rounds_file_rejects_empty_name(self):
        # ",10" would seed an unnamed round (blank board column); refuse loudly.
        with tempfile.NamedTemporaryFile(
            "w", suffix=".txt", delete=False, encoding="utf-8"
        ) as fh:
            fh.write(",10\n")
            path = fh.name
        with self.assertRaises(CommandError) as ctx:
            call_command("seed_event", rounds_file=path)
        self.assertIn("empty round name", str(ctx.exception))
        # Atomic handler: no default five rounds land either.
        self.assertEqual(Round.objects.count(), 0)
        Path(path).unlink()

    def test_duplicate_candidate_number_raises(self):
        # Last-wins would silently drop the earlier entry's name.
        with self.assertRaises(CommandError) as ctx:
            call_command("seed_event", candidates="1=Alice;1=Bea")
        self.assertIn("duplicate candidate number 1", str(ctx.exception))
        self.assertEqual(Candidate.objects.count(), 0)

    def test_duplicate_candidate_number_across_sources_raises(self):
        # --candidates and the roster file merge into one dict; a collision
        # between the two sources is just as silent.
        with tempfile.NamedTemporaryFile(
            "w", suffix=".txt", delete=False, encoding="utf-8"
        ) as fh:
            fh.write("1,Alice\n2,Bea\n")
            path = fh.name
        with self.assertRaises(CommandError) as ctx:
            call_command("seed_event", candidates="1=Alice Santos", file=path)
        self.assertIn("duplicate candidate number 1", str(ctx.exception))
        self.assertEqual(Candidate.objects.count(), 0)
        Path(path).unlink()


class ResetScoresCommandTests(TestCase):
    def setUp(self):
        self.rnd = make_round()
        self.cand = make_candidate()
        self.judge = make_judge()
        add_score(self.rnd, self.cand, self.judge, 8)

    def test_without_yes_it_refuses_and_keeps_scores(self):
        with self.assertRaises(CommandError) as ctx:
            call_command("reset_scores")
        self.assertIn("--yes", str(ctx.exception))
        self.assertEqual(Score.objects.count(), 1)

    def test_with_yes_wipes_scores_but_keeps_roster(self):
        call_command("reset_scores", yes=True)
        self.assertEqual(Score.objects.count(), 0)
        self.assertEqual(Round.objects.count(), 1)
        self.assertEqual(Candidate.objects.count(), 1)
        self.assertEqual(Judge.objects.count(), 1)

    def test_reset_on_empty_log_is_safe(self):
        Score.objects.all().delete()
        call_command("reset_scores", yes=True)  # must not raise
        self.assertEqual(Score.objects.count(), 0)