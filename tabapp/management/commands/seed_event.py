"""Seed the five scoring rounds + event roster (candidates, judges) in one shot.

Round names and max scores come from the August 2026 event workbook; grand
total = sum of round averages (max 100).

Usage examples:
    python manage.py seed_event --judges "Juan Dela Cruz;Ana Reyes" \
        --candidates "1=Alice Santos;2=Bea Cruz"
    python manage.py seed_event --file roster.txt --pageant "Miss Totolan 2026"

roster.txt format (blank lines and #-comments ignored):
    1,Alice Santos
    2,Bea Cruz

Judges get a linked login account (username = derived email, default password
`judge123`) so they can sign in and score. Change passwords before the event if
you care; this is a LAN-only appliance.
"""
import re

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from tabapp.models import Brand, Candidate, Judge, Round, Score, User

# The five scored rounds from the August 2026 event workbook.
DEFAULT_ROUNDS = [
    ("Production Number", 10),
    ("Talent", 10),
    ("Interview", 30),
    ("Swimsuit", 25),
    ("Evening Gown", 25),
]

DEFAULT_JUDGE_PASSWORD = "judge123"


def slug_email(name, taken):
    """Derive a unique judge email from a display name."""
    base = re.sub(r"[^a-z0-9]+", ".", name.lower()).strip(".") or "judge"
    email, n = f"{base}@event.local", 2
    while email in taken:
        email = f"{base}{n}@event.local"
        n += 1
    return email


def parse_candidates(opts):
    """Merge --candidates ('1=Name;2=Name') and --file lines into {number: name}."""
    out = {}
    if opts["candidates"]:
        for part in opts["candidates"].split(";"):
            part = part.strip()
            if not part:
                continue
            if "=" not in part:
                raise CommandError(f"--candidates entry needs 'NUMBER=Name': {part!r}")
            num_s, name = part.split("=", 1)
            try:
                num = int(num_s)
            except ValueError:
                raise CommandError(f"candidate number must be an integer: {num_s!r}")
            if not name.strip():
                raise CommandError(f"empty name for candidate {num}")
            if num in out:
                # Last-wins would silently drop the earlier entry's intent.
                raise CommandError(f"duplicate candidate number {num} in seeding input")
            out[num] = name.strip()
    if opts["file"]:
        with open(opts["file"], encoding="utf-8") as fh:
            for line in fh:
                line = line.split("#", 1)[0].strip()
                if not line:
                    continue
                num_s, _, name = line.partition(",")
                try:
                    num = int(num_s.strip())
                except ValueError:
                    raise CommandError(f"bad roster line (want 'NUMBER,Name'): {line!r}")
                if not name.strip():
                    # Same contract as --candidates: a blank-named candidate is useless.
                    raise CommandError(f"empty name for candidate {num}")
                if num in out:
                    raise CommandError(f"duplicate candidate number {num} in seeding input")
                out[num] = name.strip()
    return out


class Command(BaseCommand):
    help = "Seed rounds and the event roster (candidates + judges)."

    def add_arguments(self, parser):
        parser.add_argument("--pageant", default="", help="Pageant name for Brand.")
        parser.add_argument(
            "--candidates",
            default="",
            help="Semicolon-separated 'NUMBER=Name' entries.",
        )
        parser.add_argument(
            "--file", default="", help="Roster file: one 'NUMBER,Name' per line."
        )
        parser.add_argument(
            "--judges",
            default="",
            help="Semicolon-separated judge names; each gets a linked login.",
        )
        parser.add_argument(
            "--judge-password",
            default=DEFAULT_JUDGE_PASSWORD,
            help=f"Password for new judge accounts (default: {DEFAULT_JUDGE_PASSWORD}).",
        )
        parser.add_argument(
            "--rounds-file",
            default="",
            help="Optional 'NAME,MAX_SCORE' per line to override the default five rounds.",
        )

    @transaction.atomic
    def handle(self, *args, **opts):
        rounds_file = opts.get("rounds_file") or None
        rounds_def = self._rounds(rounds_file)
        candidates = parse_candidates(opts)
        judge_names = [n.strip() for n in (opts.get("judges") or "").split(";") if n.strip()]

        # Idempotency guard: refuse to wipe an existing event by accident.
        if Score.objects.exists():
            raise CommandError(
                "Scores already exist; refusing to seed over a live event. "
                "Reset scores first (python manage.py reset_scores or the admin UI) "
                "if you really mean to reseed."
            )

        created_rounds = 0
        for order, (name, max_score) in enumerate(rounds_def, start=1):
            rnd, created = Round.objects.get_or_create(
                name=name, defaults={"max_score": max_score, "order": order}
            )
            if not created:
                rnd.max_score, rnd.order = max_score, order
                rnd.save(update_fields=["max_score", "order"])
            created_rounds += 1

        created_cands = 0
        for num in sorted(candidates):
            cand, _ = Candidate.objects.update_or_create(
                number=num, defaults={"name": candidates[num], "active": True}
            )
            created_cands += 1

        taken_emails = set(User.objects.values_list("email", flat=True))
        created_judges = 0
        for name in judge_names:
            email = slug_email(name, taken_emails)
            taken_emails.add(email)
            user, u_created = User.objects.get_or_create(
                username=email,
                defaults={
                    "email": email,
                    "role": "judge",
                    "is_active": True,
                    "is_staff": False,
                },
            )
            if u_created:
                user.set_password(opts["judge_password"])
                user.save()
            judge, _ = Judge.objects.update_or_create(email=email, defaults={"name": name})
            judge.user = user
            judge.save(update_fields=["user"])
            created_judges += 1

        if opts.get("pageant"):
            brand, _ = Brand.objects.get_or_create(pk=1)
            brand.pageant_name = opts["pageant"]
            brand.save(update_fields=["pageant_name"])

        self.stdout.write(
            self.style.SUCCESS(
                f"Seeded {created_rounds} rounds, {created_cands} candidates, "
                f"{created_judges} judges."
            )
        )
        if judge_names:
            self.stdout.write(
                f"Judge logins use derived emails (e.g. first name + last name @event.local), "
                f"password '{opts['judge_password']}'. See 'python manage.py shell' to list users."
            )

    def _rounds(self, rounds_file):
        if not rounds_file:
            return DEFAULT_ROUNDS
        out = []
        seen_names = set()
        with open(rounds_file, encoding="utf-8") as fh:
            for line in fh:
                line = line.split("#", 1)[0].strip()
                if not line:
                    continue
                name_s, _, max_s = line.partition(",")
                try:
                    max_score = float(max_s.strip())
                except ValueError:
                    raise CommandError(f"bad rounds line (want 'NAME,MAX_SCORE'): {line!r}")
                name = name_s.strip()
                if not name:
                    # Same contract as candidates: an unnamed round is useless
                    # (and would render as a blank board column).
                    raise CommandError(f"empty round name in {rounds_file!r}: {line!r}")
                if max_score <= 0:
                    # A zero/negative cap makes the round unscoreable (every value
                    # fails min<=value<=max); refuse loudly at setup time.
                    raise CommandError(f"max score must be positive: {line!r}")
                if name in seen_names:
                    # The same name twice would collapse via get_or_create, one
                    # round's intent silently overwritten by the other's.
                    raise CommandError(f"duplicate round name in {rounds_file!r}: {name!r}")
                seen_names.add(name)
                out.append((name, max_score))
        if not out:
            raise CommandError(f"rounds file produced no rounds: {rounds_file!r}")
        return out