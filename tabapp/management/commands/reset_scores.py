"""Delete every Score row (candidates/rounds/judges are kept).

Mirrors the admin UI's "Reset all scores" action for use when the server is
headless. Requires --yes to run so it can't fire by accident.

Usage:
    python manage.py reset_scores --yes
"""
from django.core.management.base import BaseCommand, CommandError

from tabapp.models import Candidate, Score


class Command(BaseCommand):
    help = "Delete all scores and reset the finalist cast (keeps candidates, rounds, judges)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--yes", action="store_true", help="Confirm the destructive reset."
        )

    def handle(self, *args, **opts):
        count = Score.objects.count()
        if not opts["yes"]:
            raise CommandError(f"This would delete {count} score(s). Re-run with --yes.")
        Score.objects.all().delete()
        # A reset wipes the competition state too: no cast survives a reset.
        finalists = Candidate.objects.filter(is_finalist=True).count()
        Candidate.objects.update(is_finalist=False)
        self.stdout.write(self.style.SUCCESS(
            f"Deleted {count} scores; cleared {finalists} finalist(s)."
        ))