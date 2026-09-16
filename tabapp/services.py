"""Scoring engine: compute the live leaderboard from the Score log.

Rule (from Miss Totolan.xlsx):
  - round average = mean of valid judge inputs for a candidate in a round
  - grand total = sum of the per-round averages across all non-finalized + finalized rounds
  - rank descending, deterministic tie-break by candidate number

Computed from the Score log on demand; never stored under load (reads never scan).
"""
from decimal import Decimal
from django.db.models import Avg, Q
from tabapp.models import Brand, Candidate, Round, Score


def _round_averages(candidate):
    """Mean of valid judge inputs per round for a candidate."""
    rows = list(
        Score.objects.filter(candidate=candidate)
        .values("round_field_id")
        .annotate(avg=Avg("value"))
    )
    return {r["round_field_id"]: (r["avg"] or Decimal(0)) for r in rows}


def compute_leaderboard():
    """Return the full leaderboard: per-candidate round averages + grand total + rank."""
    rounds = list(Round.objects.all())
    active_candidates = Candidate.objects.filter(active=True)

    board = []
    for cand in active_candidates:
        avgs = _round_averages(cand)
        rounds_detail = []
        grand_total = 0.0
        for rnd in rounds:
            avg = avgs.get(rnd.id, Decimal(0))
            rounds_detail.append(
                {"round": rnd.name, "avg": float(avg), "max": rnd.max_score}
            )
            grand_total += float(avg)
        board.append(
            {
                "candidate": cand.pk,
                "number": cand.number,
                "name": cand.name,
                "rounds": rounds_detail,
                "grand_total": float(grand_total),
            }
        )

    # Sort descending by grand total; deterministic tie-break by candidate number.
    board.sort(key=lambda r: (-r["grand_total"], r["number"]))
    for i, row in enumerate(board, start=1):
        row["rank"] = i
    return board


def current_brand():
    brand, _ = Brand.objects.get_or_create(pk=1)
    return brand


def serialize_palette(palette):
    """CSS custom properties from the palette for template use."""
    css_vars = {f"--{k}": v for k, v in palette.items()}
    vars_str = " ".join(f"{k}:{v}" for k, v in css_vars.items())
    return vars_str


def round_active(rnd):
    """A round is active (scoreable) while not finalized."""
    return not rnd.finalized
