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
    """Main leaderboard: per-candidate round averages + grand total + rank.

    Two-stage mode on: Stage 1 (preliminary) rounds only, and they are what
    selects the finalists, and each row carries ``is_finalist`` so the board
    can badge advancing candidates. Mode off (the common case): every round
    counts and there is no cast concept, so ``is_finalist`` is always False.
    """
    brand = current_brand()
    two_stage = brand.two_stage_enabled
    if two_stage:
        rounds = list(Round.objects.filter(stage=Round.STAGE_PRELIM).order_by("order", "name"))
    else:
        rounds = list(Round.objects.order_by("order", "name"))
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
                # Portrait for the live board (None when no photo uploaded).
                "photo": cand.photo.url if cand.photo else None,
                # Single-stage events have no cast; hide any stale flags so the
                # board never shows crowns when two-stage mode is off.
                "is_finalist": cand.is_finalist and two_stage,
                "rounds": rounds_detail,
                "grand_total": float(grand_total),
            }
        )

    # Sort descending by grand total; deterministic tie-break by candidate number.
    board.sort(key=lambda r: (-r["grand_total"], r["number"]))
    for i, row in enumerate(board, start=1):
        row["rank"] = i

    _mark_best_per_category(board)
    return board


def compute_finalist_board():
    """Stage 2 (finals) leaderboard for the announced finalists only.

    A finalist's final total = carried-over Stage 1 points + sum of Stage 2 round
    averages, where carryover = ``carryover_percent``% of their Stage 1 total
    (0 by default; finals scored from scratch). Empty list until finalists exist.
    """
    brand = current_brand()
    if not brand.two_stage_enabled:
        return []   # single-stage event: no cast, no finals sheet

    prelim_rounds = list(Round.objects.filter(stage=Round.STAGE_PRELIM).order_by("order", "name"))
    final_rounds = list(Round.objects.filter(stage=Round.STAGE_FINAL).order_by("order", "name"))
    finalists = Candidate.objects.filter(active=True, is_finalist=True)

    carry_pct = brand.carryover_percent / 100.0
    board = []
    for cand in finalists:
        avgs = _round_averages(cand)
        prelim_total = sum(
            float(avgs.get(r.id, Decimal(0))) for r in prelim_rounds
        )
        carryover = prelim_total * carry_pct

        rounds_detail = []
        stage2_total = 0.0
        for rnd in final_rounds:
            avg = avgs.get(rnd.id, Decimal(0))
            rounds_detail.append(
                {"round": rnd.name, "avg": float(avg), "max": rnd.max_score}
            )
            stage2_total += float(avg)

        board.append(
            {
                "candidate": cand.pk,
                "number": cand.number,
                "name": cand.name,
                "photo": cand.photo.url if cand.photo else None,
                "is_finalist": True,
                "prelim_total": round(prelim_total, 3),
                "carryover": round(carryover, 3),
                "rounds": rounds_detail,
                "grand_total": round(carryover + stage2_total, 3),
            }
        )

    board.sort(key=lambda r: (-r["grand_total"], r["number"]))
    for i, row in enumerate(board, start=1):
        row["rank"] = i

    _mark_best_per_category(board)
    return board


# Floats coming out of Decimal averages can differ in the last ulp for what a
# judge would call a tie; compare with a hair of slack.
_BEST_EPS = 1e-9


def _mark_best_per_category(board):
    """Flag the top scorer of every category on each leaderboard row.

    Adds two keys per row, consumed by the live board renderer:
      - ``best_rounds``: bool per round column, True when that candidate's
        average ties (or beats) the column maximum;
      - ``best_total``:  True when the grand total ties the overall maximum.

    Columns nobody has scored yet (maximum <= 0) stay unmarked, so a fresh
    board never lights up entirely. Ties highlight every tied candidate.
    """
    if not board:
        return
    col_best = [0.0] * len(board[0]["rounds"])
    total_best = 0.0
    for row in board:
        for i, rd in enumerate(row["rounds"]):
            if rd["avg"] > col_best[i]:
                col_best[i] = rd["avg"]
        if row["grand_total"] > total_best:
            total_best = row["grand_total"]
    for row in board:
        row["best_rounds"] = [
            col_best[i] > 0 and rd["avg"] >= col_best[i] - _BEST_EPS
            for i, rd in enumerate(row["rounds"])
        ]
        row["best_total"] = total_best > 0 and (
            row["grand_total"] >= total_best - _BEST_EPS
        )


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
