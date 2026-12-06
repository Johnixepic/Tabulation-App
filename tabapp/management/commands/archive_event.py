"""Snapshot the whole event to timestamped JSON + CSV files (read-only).

The app is deliberately single-event: one pageant at a time, archived when
finalized. This command writes the permanent record — brand settings, roster,
rounds, judges and every score row with its audit timestamps — plus a flat
CSV of scores for spreadsheets. It never mutates the database; pair it with
`reset_scores --yes` when starting a fresh event on the same server.

Usage:
    python manage.py archive_event [--label NIGHT-1] [--out archives/]
"""
import csv
import json
from pathlib import Path

from django.core.management.base import BaseCommand
from django.utils import timezone
from django.utils.text import slugify

from tabapp.models import Brand, Candidate, Judge, Round, Score
from tabapp.services import compute_finalist_board, compute_leaderboard


class Command(BaseCommand):
    help = "Archive the event (brand, roster, rounds, judges, scores) to JSON + CSV."

    def add_arguments(self, parser):
        parser.add_argument(
            "--out", default="archives",
            help="Directory for archive files (created if missing). Default: archives/",
        )
        parser.add_argument(
            "--label", default="",
            help="Optional label embedded in the file names, e.g. NIGHT-1.",
        )

    def handle(self, *args, **opts):
        out_dir = Path(opts["out"])
        out_dir.mkdir(parents=True, exist_ok=True)
        stamp = timezone.now().strftime("%Y%m%d_%H%M%S")
        label = f"_{slugify(opts['label'])}" if opts["label"] else ""

        brand = Brand.objects.first()
        candidates = list(Candidate.objects.order_by("number"))
        rounds = list(Round.objects.order_by("order", "id"))
        judges = list(Judge.objects.order_by("name", "id"))
        scores = list(
            Score.objects.select_related("judge", "candidate", "round_field")
            .order_by("round_field__order", "candidate__number", "judge__name")
        )

        payload = {
            "archived_at": timezone.now().isoformat(),
            "label": opts["label"] or None,
            "brand": None if brand is None else {
                "pageant_name": brand.pageant_name,
                "slogan": brand.slogan,
                "palette": brand.palette,
                "board_public": brand.board_public,
                "two_stage_enabled": brand.two_stage_enabled,
                "finalist_count": brand.finalist_count,
                "carryover_percent": brand.carryover_percent,
            },
            "candidates": [
                {"number": c.number, "name": c.name, "email": c.email, "active": c.active,
                 "is_finalist": c.is_finalist}
                for c in candidates
            ],
            "rounds": [
                {"name": r.name, "max_score": float(r.max_score), "min_score": float(r.min_score),
                 "order": r.order, "stage": r.stage, "finalized": r.finalized}
                for r in rounds
            ],
            "judges": [{"name": j.name, "email": j.email} for j in judges],
            # Final standings as of archive time — computed with the same engine
            # the live board uses, so the snapshot matches what was on screen.
            "leaderboard": compute_leaderboard(),
            "finalist_board": compute_finalist_board(),
            "scores": [
                {
                    "judge": s.judge.name if s.judge else None,
                    "candidate_number": s.candidate.number,
                    "candidate_name": s.candidate.name,
                    "round": s.round_field.name,
                    "value": float(s.value),
                    "created_at": s.created_at.isoformat() if s.created_at else None,
                    "edited_at": s.edited_at.isoformat() if s.edited_at else None,
                }
                for s in scores
            ],
        }

        json_path = out_dir / f"event_{stamp}{label}.json"
        csv_path = out_dir / f"scores_{stamp}{label}.csv"
        json_path.write_text(json.dumps(payload, indent=2))

        with csv_path.open("w", newline="") as fh:
            writer = csv.writer(fh)
            writer.writerow(["judge", "candidate_number", "candidate_name", "round",
                             "value", "created_at", "edited_at"])
            for row in payload["scores"]:
                writer.writerow([row["judge"], row["candidate_number"], row["candidate_name"],
                                 row["round"], row["value"], row["created_at"], row["edited_at"]])

        self.stdout.write(self.style.SUCCESS(
            f"Archived {len(scores)} score(s), {len(candidates)} candidate(s), "
            f"{len(rounds)} round(s) to {json_path} and {csv_path}"
        ))