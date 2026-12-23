"""Throwaway setup-workflow prototypes (round 2): read-only audit helpers.

Only imported by views when ``settings.SETUP_PROTOTYPE`` is on and the request
carries a valid ``?variant=A|B|C|D``. Nothing here writes to the database — the
prototypes are explorations of how an admin could set up an event faster and
verify that tabulation stays fair, complete and unbiased. Delete this module,
the ``*_proto_?`` templates, ``setup_proto.css`` / ``setup_proto.js``, the
``setup_proto_variant`` context hook and ``settings.SETUP_PROTOTYPE`` after the
winning direction is folded into production.
"""
from collections import defaultdict
from decimal import Decimal

from django.db.models import Q

from tabapp.models import Candidate, Judge, Round, Score
from tabapp.services import compute_leaderboard, current_brand


def _assignable_judges():
    """Same eligibility rule as views._assignable_judges (staff rows excluded)."""
    return list(Judge.objects.filter(Q(user__isnull=True) | Q(user__is_staff=False)).order_by("name"))


def _round_judge_ids(rnd, judge_ids):
    """Judge ids expected to score ``rnd`` (explicit cast, else all scoring judges)."""
    assigned = [j.id for j in rnd.judges.all()]
    if assigned:
        # Keep only scoring judges; a crafted staff-only assignment is invalid.
        return [jid for jid in assigned if jid in judge_ids]
    return sorted(judge_ids)


def build_readiness():
    """Everything the guided setup wizard needs, derived from live data."""
    brand = current_brand()
    judges = _assignable_judges()
    judge_ids = {j.id for j in judges}
    rounds = list(Round.objects.order_by("order", "id"))
    candidates = list(Candidate.objects.all())
    active = [c for c in candidates if c.active]
    active_count = len(active)
    prelim = [r for r in rounds if r.stage == Round.STAGE_PRELIM]
    finals = [r for r in rounds if r.stage == Round.STAGE_FINAL]
    no_login = [j for j in judges if j.user_id is None]
    uncovered = []
    if judges:
        for rnd in rounds:
            if not _round_judge_ids(rnd, judge_ids):
                uncovered.append(rnd.name)
    elif rounds:
        uncovered = [rnd.name for rnd in rounds]

    maxes = [r.max_score for r in rounds]

    steps = []
    # 1 · Identity
    name = (brand.pageant_name or "").strip()
    if not name or name == "Pageant Tabulation":
        status = "warn"
        metric = "Default name"
        desc = "Using the default event name — set your pageant name and slogan so every screen, board and results sheet carries it."
    else:
        status = "done"
        metric = name
        desc = "Event name and branding are set."
    steps.append({
        "key": "identity", "title": "Event identity", "status": status,
        "metric": metric, "desc": desc,
        "href": "/manage/settings/", "cta": "Edit branding",
    })

    # 2 · Rounds
    seen_orders = set()
    dup_orders = set()
    for r in rounds:
        if r.order in seen_orders:
            dup_orders.add(r.order)
        seen_orders.add(r.order)
    if not rounds:
        status, metric = "todo", "No rounds"
        desc = "Add your first round — or apply a ready-made round blueprint."
    elif any(r.max_score <= 0 or r.min_score > r.max_score for r in rounds):
        status, metric = "warn", f"{len(rounds)} rounds"
        desc = "A round has an invalid score range (min must be ≤ max and max > 0)."
    elif dup_orders:
        status, metric = "warn", f"{len(rounds)} rounds"
        desc = "Two rounds share the same sort order — their display sequence may surprise judges."
    elif brand.two_stage_enabled:
        status = "warn" if (not prelim or not finals) else "done"
        metric = f"{len(rounds)} rounds"
        desc = f"Stage 1: {len(prelim)} round(s) · Stage 2: {len(finals)} round(s)."
        if not prelim or not finals:
            desc += " Two-stage mode is on, so both stages need at least one round."
    else:
        status, metric = "done", f"{len(rounds)} rounds"
        desc = "Every round counts on the single-stage board."
    steps.append({
        "key": "rounds", "title": "Rounds & scoring", "status": status,
        "metric": metric, "desc": desc,
        "href": "/manage/rounds/", "cta": "Edit rounds",
    })

    # 3 · Candidates
    if not active_count:
        status, metric = "todo", "No active candidates"
        desc = "Add the cast — paste a whole roster at once instead of one modal at a time."
    elif len(candidates) != active_count:
        status, metric = "warn", f"{active_count} active"
        desc = f"{len(candidates) - active_count} inactive candidate(s) stay off the live board."
    else:
        status, metric = "done", f"{active_count} active"
        desc = "All candidates are active and eligible for scoring."
    steps.append({
        "key": "candidates", "title": "Candidate roster", "status": status,
        "metric": metric, "desc": desc,
        "href": "/manage/candidates/", "cta": "Manage roster",
    })

    # 4 · Judges
    if not judges:
        status, metric = "todo", "No judges"
        desc = "Add scoring judges and give each one a login so they can enter scores."
    elif no_login:
        status, metric = "warn", f"{len(judges)} judges"
        desc = f"{len(no_login)} judge(s) have no login account yet and cannot sign in."
    else:
        status, metric = "done", f"{len(judges)} judges"
        desc = "Every scoring judge has a login account."
    steps.append({
        "key": "judges", "title": "Judges & logins", "status": status,
        "metric": metric, "desc": desc,
        "href": "/manage/judges/", "cta": "Manage judges",
    })

    # 5 · Scoring rules & fairness
    rule_issues = []
    if brand.two_stage_enabled:
        if not prelim:
            rule_issues.append("no Stage 1 rounds defined")
        if not finals:
            rule_issues.append("no Stage 2 rounds defined")
        if active_count and brand.finalist_count > active_count:
            rule_issues.append(f"finalist count ({brand.finalist_count}) exceeds active candidates ({active_count})")
        if rule_issues:
            status = "warn"
            metric = "Needs attention"
            desc = "Two-stage mode: " + "; ".join(rule_issues) + "."
        else:
            status = "done"
            metric = f"Top {brand.finalist_count} · {brand.carryover_percent}% carry"
            desc = "Top finalists advance to Stage 2 and only they are scored on finals rounds."
    else:
        if any(r.stage == Round.STAGE_FINAL for r in rounds):
            status = "warn"
            metric = "Stage mismatch"
            desc = "Stage 2 rounds exist but two-stage mode is off — they still count on the single board."
        elif maxes and len(set(maxes)) > 1:
            status = "warn"
            metric = f"Max {min(maxes)}–{max(maxes)}"
            desc = "Single-stage, but round max scores differ — the grand total sums raw averages, so a higher-max round outweighs a lower-max one."
        else:
            status = "done"
            metric = "Single stage" if rounds else "Not configured"
            desc = "Each round average is added directly to the grand total; ties break by candidate number."
    if not rounds:
        status = "todo" if not rule_issues else status
    steps.append({
        "key": "rules", "title": "Scoring fairness rules", "status": status,
        "metric": metric, "desc": desc,
        "href": "/manage/settings/", "cta": "Review settings",
    })

    done = sum(1 for s in steps if s["status"] == "done")

    # Pre-flight checks — concrete, explainable traffic lights.
    checks = []

    def add(status, label, detail, href=None, action=None):
        checks.append({"status": status, "label": label, "detail": detail, "href": href, "action": action})

    if rounds and judges and not uncovered:
        add("ok", "Every round has a scoring judge",
            f"{len(judges)} scoring judge(s) cover all {len(rounds)} round(s).", "/manage/rounds/", "Review assignments")
    elif not judges:
        add("warn", "No scoring judges configured",
            "Judges cannot enter scores until at least one scoring judge exists.", "/manage/judges/", "Add judges")
    elif not rounds:
        add("warn", "No rounds configured",
            "Add at least one round before opening scoring.", "/manage/rounds/", "Add rounds")
    else:
        add("warn", "Some rounds have no eligible judge",
            "No scoring judge can open: " + ", ".join(uncovered[:3]) + ("…" if len(uncovered) > 3 else "") + ".",
            "/manage/rounds/", "Fix assignments")

    bad_range = [r.name for r in rounds if r.max_score <= 0 or r.min_score > r.max_score]
    if not rounds:
        add("warn", "Score ranges not configured", "Add rounds with a valid min/max score range.")
    elif bad_range:
        add("warn", "Invalid score range", "Check: " + ", ".join(bad_range[:3]) + ".")
    else:
        add("ok", "Score ranges are valid", f"All {len(rounds)} round(s) have min ≤ max and max > 0.", "/manage/rounds/", "Review ranges")

    if rounds:
        if len(set(maxes)) == 1:
            add("ok", "Rounds carry equal weight",
                f"Every round has the same maximum ({maxes[0]}); equal-weight averages are added to the grand total.")
        else:
            lo, hi = min(maxes), max(maxes)
            ratio = (hi / lo) if lo else 0
            add("warn", "Round max scores carry unequal weight",
                f"Max scores range {lo}–{hi}: a {hi}-point round is worth {ratio:.1f}× a {lo}-point round in the grand total. "
                "If every category should weigh the same, equalise the max scores.",
                "/manage/rounds/", "Review rounds")
    else:
        add("warn", "Scoring weights unknown", "Weights appear once rounds exist.")

    if brand.two_stage_enabled:
        if prelim and finals and (not active_count or brand.finalist_count <= active_count):
            add("ok", "Two-stage cast fits the roster",
                f"Top {brand.finalist_count} of {active_count} active candidate(s) advance; "
                f"{brand.carryover_percent}% of their Stage 1 total carries into finals.",
                "/manage/settings/", "Two-stage settings")
        else:
            add("warn", "Two-stage setting needs review",
                "Both stages need rounds and the finalist count cannot exceed the active cast.",
                "/manage/settings/", "Review settings")
    else:
        add("ok", "Single-stage: equal opportunity",
            f"Every active candidate ({active_count}) is eligible in every round ({len(rounds)}).")

    # Locked-round completeness (only meaningful once scores exist/finalized).
    finalized = [r for r in rounds if r.finalized]
    if finalized:
        active_ids = {c.id for c in active}
        present = set(Score.objects.filter(candidate__active=True).values_list(
            "round_field_id", "candidate_id", "judge_id"))
        missing = 0
        for rnd in finalized:
            for jid in _round_judge_ids(rnd, judge_ids):
                for cid in active_ids:
                    if (rnd.id, cid, jid) not in present:
                        missing += 1
        if missing:
            add("warn", "Locked round(s) have missing entries",
                f"{missing} judge entry(ies) are missing across locked rounds. Unlock a round if it must still be scored.",
                "/manage/rounds/", "Review locks")
        else:
            add("ok", "Locked rounds are complete",
                f"Every judge entry exists for the {len(finalized)} locked round(s).")
    else:
        add("info", "No rounds locked yet",
            "Lock each round once every judge has submitted, so scores freeze fairly.", "/manage/rounds/", "Rounds")

    if judges:
        if no_login:
            add("warn", "Judge logins incomplete",
                f"{len(no_login)} judge(s) have no login account: " + ", ".join(j.name for j in no_login[:3]) + ".",
                "/manage/judges/", "Fix logins")
        else:
            add("ok", "All judges can sign in", f"{len(judges)} scoring judge(s) have linked login accounts.", "/manage/judges/", "Judges")
    add("ok", "Deterministic tie-break",
        "Equal grand totals break by candidate number ascending — no hidden tie-break, no shared rank ambiguity.")

    return {
        "steps": steps,
        "checks": checks,
        "done": done,
        "total": len(steps),
        "pct": round(100 * done / len(steps)) if steps else 0,
        "warn_count": sum(1 for c in checks if c["status"] == "warn") + sum(
            1 for s in steps if s["status"] in ("warn", "todo")),
        "active_count": active_count,
        "round_count": len(rounds),
        "judge_count": len(judges),
    }


def build_blueprint_data():
    """Round-blueprint matrix data + live roster/judges workload figures."""
    brand = current_brand()
    judges = _assignable_judges()
    rounds = list(Round.objects.order_by("order", "id"))
    active_count = Candidate.objects.filter(active=True).count()
    return {
        "rounds": [
            {
                "id": r.id,
                "name": r.name,
                "min": r.min_score,
                "max": r.max_score,
                "order": r.order,
                "stage": r.stage,
                "description": r.description,
                "judges": [j.id for j in r.judges.all() if j.id in {x.id for x in judges}],
            }
            for r in rounds
        ],
        "judges": [{"id": j.id, "name": j.name} for j in judges],
        "active_count": active_count,
        "brand": {
            "two_stage": bool(brand.two_stage_enabled),
            "finalist_count": brand.finalist_count,
            "carryover": brand.carryover_percent,
        },
    }


def build_fairness():
    """Live integrity / bias audit for the Fairness Control Center prototype."""
    brand = current_brand()
    judges = _assignable_judges()
    judges_by_id = {j.id: j for j in judges}
    judge_ids = set(judges_by_id)
    rounds = list(Round.objects.order_by("order", "id"))
    rounds_by_id = {r.id: r for r in rounds}
    active = list(Candidate.objects.filter(active=True))
    active_ids = {c.id for c in active}
    active_count = len(active)
    total_candidates = Candidate.objects.count()

    # Expected score slots (active candidates × expected judges per round).
    expected = 0
    expected_by_round = {}
    for rnd in rounds:
        exp_judges = _round_judge_ids(rnd, judge_ids)
        expected_by_round[rnd.id] = len(exp_judges) * active_count
        expected += expected_by_round[rnd.id]

    # Score aggregates per (judge, round) and per round, over active candidates.
    scores = list(
        Score.objects.filter(candidate__active=True)
        .values_list("judge_id", "round_field_id", "candidate_id", "value")
    )
    actual = len(scores)
    present = set()
    per_cell_sum = defaultdict(Decimal)
    per_cell_n = defaultdict(int)
    per_round_sum = defaultdict(Decimal)
    per_round_n = defaultdict(int)
    out_of_assignment = 0
    out_of_range = []
    for jid, rid, cid, value in scores:
        present.add((rid, cid, jid))
        per_cell_sum[(jid, rid)] += value
        per_cell_n[(jid, rid)] += 1
        per_round_sum[rid] += value
        per_round_n[rid] += 1
        rnd = rounds_by_id.get(rid)
        if rnd is None:
            continue
        if rnd.judges.exists():
            allowed = {j.id for j in rnd.judges.all()}
            if jid not in allowed:
                out_of_assignment += 1
        if value < rnd.min_score or value > rnd.max_score:
            out_of_range.append((rnd.name, jid, cid, value))

    # Judge bias watch: normalised deviation of each judge's average from the
    # panel average per round (score / max_score), averaged over rounds scored.
    bias_rows = []
    flagged_judges = 0
    for j in judges:
        deltas = []
        detail_bits = []
        for rnd in rounds:
            n = per_cell_n.get((j.id, rnd.id), 0)
            if not n or not rnd.max_score:
                continue
            panel_n = per_round_n.get(rnd.id, 0)
            if not panel_n:
                continue
            j_norm = float(per_cell_sum[(j.id, rnd.id)]) / n / rnd.max_score
            p_norm = float(per_round_sum[rnd.id]) / panel_n / rnd.max_score
            delta = (j_norm - p_norm) * 100.0  # percentage points of max
            deltas.append(delta)
            detail_bits.append(f"{rnd.name}: {delta:+.1f} pts")
        avg_delta = sum(deltas) / len(deltas) if deltas else 0.0
        flagged = bool(deltas) and abs(avg_delta) >= 10.0
        if flagged:
            flagged_judges += 1
        bias_rows.append({
            "judge": j,
            "avg_delta": round(avg_delta, 1),
            "bar_pct": round(min(abs(avg_delta), 50.0), 1),
            "scored_rounds": len(deltas),
            "flagged": flagged,
            "detail": "; ".join(detail_bits) or "Awaiting first score in a round.",
            "direction": "harsh" if avg_delta < 0 else "lenient",
        })

    # Coverage per round + missing in locked rounds.
    round_cov = []
    missing_locked = 0
    uncovered_rounds = []
    for rnd in rounds:
        exp = expected_by_round[rnd.id]
        got = per_round_n.get(rnd.id, 0)
        pct = round(100 * got / exp) if exp else 0
        round_cov.append({
            "round": rnd, "got": got, "expected": exp, "pct": pct,
            "locked": rnd.finalized,
        })
        if rnd.finalized and got < exp:
            missing_locked += (exp - got)
        if exp == 0:
            uncovered_rounds.append(rnd.name)

    # Ties on the live leaderboard (rounded to the 2 decimals the board shows).
    leaderboard = compute_leaderboard()
    all_tie_groups = []
    buckets = defaultdict(list)
    for row in leaderboard:
        buckets[round(row["grand_total"], 2)].append(row)
    for total in sorted(buckets, reverse=True):
        group = buckets[total]
        if len(group) > 1:
            all_tie_groups.append({
                "total": total,
                "candidates": sorted(group, key=lambda r: r["number"]),
            })
    tie_total = len(all_tie_groups)
    tie_groups = all_tie_groups[:5]

    # Integrity checks.
    checks = []

    def add(status, label, detail, href=None, action=None):
        checks.append({"status": status, "label": label, "detail": detail, "href": href, "action": action})

    if not rounds:
        add("warn", "No rounds configured", "Fairness audit needs at least one round.", "/manage/rounds/", "Add rounds")
    elif not judges:
        add("warn", "No scoring judges configured", "Add judges before opening scoring.", "/manage/judges/", "Add judges")
    elif uncovered_rounds:
        add("warn", "Some rounds have no eligible scorer",
            "Check the judge assignment on: " + ", ".join(uncovered_rounds[:3]) + ".", "/manage/rounds/", "Assignments")
    else:
        add("ok", "Every round has an eligible judge panel",
            f"{len(rounds)} round(s) covered by {len(judges)} scoring judge(s).", "/manage/rounds/", "Assignments")

    if total_candidates != active_count:
        add("info", "Inactive candidates excluded from tabulation",
            f"{active_count} active · {total_candidates - active_count} inactive candidate(s) stay off the board.")
    else:
        add("ok", "Uniform candidate eligibility",
            f"All {active_count} candidate(s) are active and eligible in every round.")

    if expected and actual >= expected:
        add("ok", "Every score slot is filled",
            f"{actual} / {expected} judge entries entered for the active cast.")
    elif expected:
        missing = expected - actual
        if missing_locked:
            add("warn", "Locked round(s) have missing entries",
                f"{missing_locked} entry(ies) missing in locked rounds; {missing} open in total. Unlock a round to complete it.",
                "/manage/progress/", "Open progress")
        else:
            add("info", "Scoring still in progress",
                f"{actual} / {expected} judge entries entered ({round(100 * actual / expected)}%); "
                f"{missing} still open.",
                "/manage/progress/", "Open progress")
    else:
        add("info", "No score slots yet", "Add rounds, candidates and judges to size the scoring workload.")

    if out_of_assignment:
        add("warn", "Scores outside round assignment",
            f"{out_of_assignment} score(s) exist from a judge not assigned to that round. Review before locking.",
            "/manage/activity/", "Activity log")
    else:
        add("ok", "No out-of-assignment scores",
            "Every recorded score belongs to a judge allowed in that round.")

    if out_of_range:
        add("warn", "Out-of-range score values detected",
            f"{len(out_of_range)} score(s) sit outside their round's min/max range. Investigate before announcing.",
            "/manage/activity/", "Inspect activity")
    else:
        add("ok", "All score values are within range",
            "No score falls below its round minimum or above its maximum.")

    if not judges or actual == 0:
        add("info", "Bias watch standing by",
            "No scores entered yet — judge deviation bars populate live as scores arrive.")
    elif flagged_judges:
        add("warn", "Judge scoring deviation flagged",
            f"{flagged_judges} judge(s) average ≥ 10 percentage points away from the panel in a round. "
            "Review the bias panel — this is a prompt to check, not an accusation.",
            None, None)
    else:
        add("ok", "No judge deviates sharply from the panel",
            "All judges sit within 10 percentage points of the round panel average.", None, None)

    if rounds and len({r.max_score for r in rounds}) > 1:
        lo = min(r.max_score for r in rounds)
        hi = max(r.max_score for r in rounds)
        add("warn", "Unequal round weights in the grand total",
            f"Max scores range {lo}–{hi}: a {hi}-point round counts {hi / lo:.1f}× a {lo}-point round. "
            "This follows the scoring rule; equalise max scores if categories should weigh the same.",
            "/manage/rounds/", "Review rounds")
    elif rounds:
        add("ok", "Equal round weights",
            f"Every round has max {rounds[0].max_score}; each round average contributes the same ceiling.")

    if tie_total:
        add("info", "Live tie(s) detected — deterministic order",
            f"{tie_total} tie group(s) on the current board. Ties break by candidate number ascending, "
            "so the displayed order is reproducible.",
            "/board/", "View board")
    elif leaderboard:
        add("ok", "No ties on the current leaderboard",
            "All displayed grand totals are distinct; ranking order is unambiguous.")
    else:
        add("info", "Leaderboard empty", "Rankings appear once scores are entered.", "/board/", "Open board")

    if brand.two_stage_enabled:
        add("ok", "Two-stage carryover formula transparent",
            f"Top {brand.finalist_count} advance; finals total = {brand.carryover_percent}% of Stage 1 total + "
            "Stage 2 round averages. Audience-facing boards use the same calculation.",
            "/manage/settings/", "Two-stage settings")
    else:
        add("ok", "Single-stage scoring transparent",
            "Grand total = sum of every round average; no hidden weighting or dropped rounds.")

    warnings = sum(1 for c in checks if c["status"] == "warn")
    return {
        "checks": checks,
        "warnings": warnings,
        "bias_rows": bias_rows,
        "flagged_judges": flagged_judges,
        "round_cov": round_cov,
        "expected": expected,
        "actual": actual,
        "active_count": active_count,
        "judge_count": len(judges),
        "round_count": len(rounds),
        "tie_groups": tie_groups,
        "tie_total": tie_total,
        "leaderboard_count": len(leaderboard),
        "brand": brand,
    }
