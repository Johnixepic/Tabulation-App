"""Views for the Local Tabulation app."""
from django.contrib import messages as msgs
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import LoginView
from django.db import transaction
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, reverse, render

from django.views.decorators.csrf import csrf_exempt
from tabapp.models import Brand, Candidate, Judge, Round, Score
from tabapp.services import compute_leaderboard, current_brand, serialize_palette


def index(request):
    """Home: send staff to the board, judges to scoring."""
    if request.user.is_authenticated:
        if request.user.role == "admin":
            return redirect("tabapp:board")
        return redirect("tabapp:score-home")
    return redirect("tabapp:login")


class StaffOrJudgeLoginView(LoginView):
    template_name = "login.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        brand = current_brand()
        ctx["brand"] = brand
        ctx["css_vars"] = serialize_palette(brand.palette)
        return ctx

    def form_valid(self, form):
        resp = super().form_valid(form)
        if not form.get_user().is_active:
            msgs.error(self.request, "This account is disabled.")
        return resp

    def get_success_url(self):
        """Route by role after login: staff -> board, judges -> scoring."""
        user = self.request.user
        if user.is_authenticated and user.role == "admin":
            return reverse("tabapp:board")
        return reverse("tabapp:score-home")


@login_required
def logout_view(request):
    logout(request)
    return redirect("tabapp:login")


def brand_json(request):
    """Public palette + rounds for the judge client (no auth needed to read branding)."""
    brand = current_brand()
    rounds = [{"id": r.id, "name": r.name, "max": r.max_score} for r in Round.objects.all()]
    return JsonResponse(
        {
            "pageant_name": brand.pageant_name,
            "slogan": brand.slogan,
            "palette": brand.palette,
            "logo": request.build_absolute_uri(brand.logo.url) if brand.logo else None,
            "rounds": rounds,
        }
    )


@login_required
def score_home(request):
    """Judge landing: pick a round to score."""
    rounds = list(Round.objects.all())
    return render(
        request, "score_home.html",
        {"rounds": rounds, "brand": current_brand()},
    )


@login_required
def round_scores(request, round_id):
    """Judge scoring screen for a single open round.

    Shows every active candidate with their existing input prefilled (if any),
    so a judge can resume without losing entered scores.
    """
    rnd = get_object_or_404(Round, pk=round_id)
    if rnd.finalized:
        msgs.warning(request, "This round is locked; no further scoring.")
        return redirect("tabapp:score-home")

    candidates = list(Candidate.objects.filter(active=True))
    judge = getattr(request.user, "judge_profile", None)
    values = {}
    if judge:
        for s in judge.scores.filter(round_field=rnd):
            values[str(s.candidate_id)] = str(s.value)

    return render(
        request, "score_round.html",
        {"round": rnd, "candidates": candidates, "values": values,
         "brand": current_brand()},
    )


@login_required
def board_view(request):
    """Live board. Staff-only unless the brand sets the board public."""
    brand = current_brand()
    if not (board_public := brand.board_public) and not request.user.is_staff:
        msgs.error(request, "The live board is staff-only.")
        return redirect("tabapp:login")
    leaderboard = compute_leaderboard()
    rounds = list(Round.objects.all())
    return render(
        request, "board.html",
        {"brand": brand, "leaderboard": leaderboard, "rounds": rounds,
         "css_vars": serialize_palette(brand.palette)},
    )


@csrf_exempt  # Idempotent upsert of a single judge input.
def score_submit(request):
    """Idempotent upsert of a single judge input + recompute leaderboard snapshot."""
    if request.method != "POST":
        return JsonResponse({"error": "POST only"}, status=405)

    # Resolve the submitting judge from the authenticated account first (audit trail),
    # then fall back to an explicit judge_email for token/script based submits.
    authed_judge = getattr(request.user, "judge_profile", None)
    judge_email = _read_json(request).get("judge_email")
    if authed_judge:
        judge = authed_judge
    elif judge_email:
        try:
            judge = Judge.objects.get(email=judge_email)
        except Judge.DoesNotExist:
            return JsonResponse({"error": "unknown judge"}, status=404)
    else:
        return JsonResponse({"error": "missing judge"}, status=400)

    round_id = _read_json(request).get("round")
    candidate_id = _read_json(request).get("candidate")
    value = _read_json(request).get("value")

    if None in (round_id, candidate_id, value):
        return JsonResponse({"error": "missing field"}, status=400)

    try:
        rnd = Round.objects.get(pk=round_id)
        cand = Candidate.objects.get(pk=candidate_id)
    except (Round.DoesNotExist, Candidate.DoesNotExist):
        return JsonResponse({"error": "invalid round/candidate"}, status=404)

    if rnd.finalized:
        return JsonResponse({"error": "round is locked"}, status=400)

    value_d = _to_decimal(value)
    if not (0 <= float(value_d) <= rnd.max_score):
        return JsonResponse({"error": "out of range"}, status=400)

    is_new = False
    with transaction.atomic():
        score, created = Score.objects.update_or_create(
            round_field=rnd, candidate=cand, judge=judge,
            defaults={"value": value_d},
        )
        if not created and not _is_same(score.value, value_d):
            score.edited_at = timezone.now()
            # Only set edited_by when we have a real authenticated user.
            if request.user.is_authenticated:
                score.edited_by = request.user
                score.save(update_fields=["value", "edited_at", "edited_by"])
            else:
                score.save(update_fields=["value"])
        is_new = created

    leaderboard = compute_leaderboard()
    from tabapp.consumers import broadcast_board
    broadcast_board(leaderboard)
    return JsonResponse({"ok": True, "created": is_new, "leaderboard": leaderboard})


def _read_json(request):
    import json
    if request.content_type == "application/json":
        try:
            return json.loads(request.body or b"{}")
        except Exception:
            return {}
    return request.POST.dict()


def _is_same(a, b):
    from decimal import Decimal
    return Decimal(str(a)) == Decimal(str(b))


def _to_decimal(value):
    from decimal import Decimal, InvalidOperation
    try:
        return Decimal(str(value))
    except InvalidOperation:
        raise ValueError("bad number")


@login_required
def finalize_round(request, round_id):
    """Admin-only: lock/unlock a round's scores."""
    if not request.user.is_staff:
        msgs.error(request, "Staff only.")
        return redirect("tabapp:board")
    rnd = Round.objects.get(pk=round_id)
    rnd.finalized = not rnd.finalized
    rnd.save(update_fields=["finalized"])
    return redirect("tabapp:board")
