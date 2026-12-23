"""Views for the Local Tabulation app."""
import secrets

from django.conf import settings
from django.contrib import messages as msgs
from django.contrib.auth import authenticate, logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.password_validation import validate_password
from django.contrib.auth.views import LoginView
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Max, Q
from django.db.utils import IntegrityError
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, reverse, render


from django.views.decorators.http import require_POST
from tabapp.broadcast import health, schedule_broadcast
from tabapp.models import (
    Brand, Candidate, ColorTheme, Judge, Round, Score, User,
    HEX_COLOR_RE, THEME_PALETTE_KEYS,
)
from tabapp.services import (
    compute_finalist_board,
    compute_leaderboard,
    current_brand,
    serialize_palette,
)
from django.utils import timezone


def _setup_variant(request):
    """Throwaway setup-prototype variant from ?variant= (None unless flag on)."""
    if not getattr(settings, "SETUP_PROTOTYPE", False):
        return None
    raw = (request.GET.get("variant") or "").upper()
    return raw if raw in {"A", "B", "C", "D"} else None


def _pk_or_404(value):
    """Coerce a request-supplied pk to int; malformed values are a 404, never a 500."""
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        raise Http404("Not found")


def index(request):
    """Home: send staff to the board, judges to scoring."""
    if request.user.is_authenticated:
        if request.user.is_staff or request.user.role == "admin":
            return redirect("tabapp:board")
        return redirect("tabapp:score_home")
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
        """Route by role after login: staff -> board, judges -> scoring.

        Accepts either flag: every staff gate in the app checks is_staff, so
        an account that is staff without the admin role slug must still land
        on the board (and vice versa) — no dead-end redirects.
        """
        user = self.request.user
        if user.is_authenticated and (user.is_staff or user.role == User.ROLE_ADMIN):
            return reverse("tabapp:board")
        return reverse("tabapp:score_home")


@login_required
def logout_view(request):
    logout(request)
    return redirect("tabapp:login")


@login_required
def user_settings(request):
    """Per-user appearance & usability settings (theme, text size).

    Preferences live on the User row, so they follow the account to any
    device on the LAN. The brand palette (admin → Event Settings) drives the
    default look; a personal theme choice overrides it per user.

    The page also carries a second form, password change — staff only (judges
    are admin-managed; their passwords change solely through the admin Reset
    on /manage/judges/). This view recognizes the form by its own fields, so
    a theme-only POST never enters that branch and vice versa (each form stays
    atomic on its own). The navbar's quick light/dark toggle POSTs here too,
    dispatched by `toggle_mode`; it flips the user's theme to its family partner
    (Guild <-> Midnight, Sapphire <-> Sapphire Night, ...) so judges can switch
    modes from any screen without losing the theme's hue.
    """
    if request.method == "POST":
        if "current_password" in request.POST:
            if not request.user.is_staff:
                msgs.error(
                    request,
                    "Password changes are managed by the event admin.",
                )
                return redirect("tabapp:user_settings")
            current = request.POST.get("current_password", "")
            new1 = request.POST.get("new_password1", "")
            new2 = request.POST.get("new_password2", "")
            user = request.user
            if not authenticate(request, username=user.username, password=current):
                msgs.error(request, "Current password is incorrect.")
            elif new1 != new2:
                msgs.error(request, "The new passwords do not match.")
            else:
                try:
                    validate_password(new1, user)
                except ValidationError as exc:
                    msgs.error(request, " ".join(exc.messages))
                else:
                    user.set_password(new1)
                    user.save(update_fields=["password"])
                    msgs.success(
                        request,
                        "Password updated. Use the new one the next time you log in.",
                    )
            return redirect("tabapp:user_settings")

        if "toggle_mode" in request.POST:
            user = request.user
            next_url = request.POST.get("next", "")
            # Only same-site relative paths; anything else lands on Settings.
            if not next_url.startswith("/") or next_url.startswith("//"):
                next_url = reverse("tabapp:user_settings")
            # Flip within the theme's light/dark family (unknown slugs fall
            # back to the Guild <-> Midnight pair).
            user.theme = User.toggle_theme(user.theme)
            user.save(update_fields=["theme"])
            return redirect(next_url)

        theme = request.POST.get("theme", "")
        text_size = request.POST.get("text_size", "")
        valid_themes = dict(User.THEME_CHOICES)
        valid_sizes = dict(User.TEXT_SIZE_CHOICES)
        if theme not in valid_themes or text_size not in valid_sizes:
            # Validate atomically: one bad field changes nothing.
            msgs.error(request, "Unknown theme or text size; nothing was changed.")
        else:
            request.user.theme = theme
            request.user.text_size = text_size
            request.user.save(update_fields=["theme", "text_size"])
            msgs.success(request, "Preferences saved.")
        return redirect("tabapp:user_settings")

    brand = current_brand()
    return render(
        request, "user_settings.html",
        {"brand": brand, "css_vars": serialize_palette(brand.palette)},
    )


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
    brand = current_brand()
    rounds = list(Round.objects.prefetch_related("judges"))
    # Two-stage mode: Stage 2 (finals) rounds only become visible once the cast
    # is announced; before that they're not scorable by anyone and would just
    # dead-end. Single-stage events show every round to everyone.
    if brand.two_stage_enabled and not Candidate.objects.filter(is_finalist=True).exists():
        rounds = [r for r in rounds if r.stage != Round.STAGE_FINAL]
    # Flag rounds this judge is not assigned to, so the card is honest before
    # they click through to a scoring form that would reject every row.
    judge = getattr(request.user, "judge_profile", None)
    for r in rounds:
        assigned_ids = {j.pk for j in r.judges.all()}
        r.judge_assigned = (
            judge is None or not assigned_ids or judge.pk in assigned_ids
        )
    return render(
        request, "score_home.html",
        {"rounds": rounds, "brand": brand,
         "css_vars": serialize_palette(brand.palette)},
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
        return redirect("tabapp:score_home")

    judge = getattr(request.user, "judge_profile", None)
    # Per-round assignment: when a round names specific judges, everyone else
    # must find out before filling a whole sheet (score_submit would reject
    # every row with 403 "not assigned to this round").
    if judge is not None and rnd.judges.exists() and not rnd.judges.filter(pk=judge.pk).exists():
        msgs.warning(request, f"You are not assigned to score {rnd.name}.")
        return redirect("tabapp:score_home")

    if rnd.stage == Round.STAGE_FINAL and current_brand().two_stage_enabled:
        # Two-stage mode: finals rounds are scored on the announced cast only.
        candidates = list(Candidate.objects.filter(active=True, is_finalist=True))
        if not candidates:
            msgs.warning(request, "Finals scoring opens once the finalists have been announced.")
            return redirect("tabapp:score_home")
    else:
        candidates = list(Candidate.objects.filter(active=True))
    values = {}
    if judge:
        for s in judge.scores.filter(round_field=rnd):
            values[str(s.candidate_id)] = str(s.value)

    brand = current_brand()
    return render(
        request, "score_round.html",
        {"round": rnd, "candidates": candidates, "values": values,
         "brand": brand, "css_vars": serialize_palette(brand.palette)},
    )


def _standings_open_to(request, brand):
    """Who may see standings (live board / results / JSON feed).

    Staff always. Anonymous viewers only when the brand marks the board
    public (event-night big screens). Authenticated judges never, even
    with the flag on; the flag exists for unauthenticated screens, and a
    judge device should not be able to sniff standings by URL.
    """
    if request.user.is_authenticated:
        return request.user.is_staff
    return brand.board_public


def _board_mode(request):
    """Which board to serve: "prelim" (Stage 1, default) or "final" (finalists).

    Single-stage events have no finals board: ``?mode=final`` falls back to
    the one and only board.
    """
    if not current_brand().two_stage_enabled:
        return "prelim"
    return "final" if request.GET.get("mode") == "final" else "prelim"


def connect_page(request):
    """Public "how do I connect?" page for judges and event screens.

    Deliberately ungated: it reveals no standings or event data, only this
    server's own address, so any device on the LAN can reach it, even when
    ``board_public`` is off (judges need the login URL regardless of whether
    the big screen is public). The address shown is the one this request
    actually arrived on (Host header), which is exactly what a judge's
    browser would use too.
    """
    brand = current_brand()
    return render(
        request, "connect.html",
        {"brand": brand,
         "login_url": request.build_absolute_uri(reverse("tabapp:login")),
         "css_vars": serialize_palette(brand.palette)},
    )


def board_view(request):
    """Live board. Staff-only unless anonymous and the brand set it public.

    Two boards share this view: ``/board/`` is the Stage 1 reference board
    (all candidates, best-per-category highlights) and ``/board/?mode=final``
    is the Finalists board (top N after Advance Finalists, with carryover).
    """
    brand = current_brand()
    if not _standings_open_to(request, brand):
        if request.user.is_authenticated:
            msgs.error(request, "Standings are hidden from judges.")
            return redirect("tabapp:score_home")
        msgs.error(request, "The live board is staff-only.")
        return redirect("tabapp:login")
    mode = _board_mode(request)
    if mode == "final":
        leaderboard = compute_finalist_board()
        rounds = list(Round.objects.filter(stage=Round.STAGE_FINAL).order_by("order", "name"))
    elif brand.two_stage_enabled:
        leaderboard = compute_leaderboard()
        rounds = list(Round.objects.filter(stage=Round.STAGE_PRELIM).order_by("order", "name"))
    else:
        # Single-stage event: one board, every round on it.
        leaderboard = compute_leaderboard()
        rounds = list(Round.objects.order_by("order", "name"))
    has_final_rounds = (
        brand.two_stage_enabled and Round.objects.filter(stage=Round.STAGE_FINAL).exists()
    )
    return render(
        request, "board.html",
        {"brand": brand, "leaderboard": leaderboard, "rounds": rounds,
         "mode": mode, "has_final_rounds": has_final_rounds,
         "carryover_percent": brand.carryover_percent,
         "finalist_count": brand.finalist_count,
         "css_vars": serialize_palette(brand.palette)},
    )


def board_data(request):
    """JSON leaderboard snapshot: polling fallback for the live board."""
    brand = current_brand()
    if not _standings_open_to(request, brand):
        return JsonResponse({"error": "not authorized"}, status=403)
    mode = _board_mode(request)
    board = compute_finalist_board() if mode == "final" else compute_leaderboard()
    return JsonResponse({"leaderboard": board, "mode": mode})


def final_results(request):
    """Printable final results: the winners announcement page.

    Gated like the live board: staff always, anonymous viewers once the brand
    marks the board public; authenticated judges never. Print CSS (style.css
    `@media print`) strips the app chrome so this page doubles as the printed
    results sheet.
    """
    brand = current_brand()
    if not _standings_open_to(request, brand):
        if request.user.is_authenticated:
            msgs.error(request, "Final results are hidden from judges.")
            return redirect("tabapp:score_home")
        msgs.error(request, "Final results are staff-only until the board is public.")
        return redirect("tabapp:login")
    leaderboard = compute_leaderboard()
    # Two-stage mode: when finalists have been announced the winners sheet is
    # the Stage 2 (finalist) ranking; otherwise fall back to the full board.
    # Single-stage events always print the one whole-event sheet.
    finalist_board = compute_finalist_board() if brand.two_stage_enabled else []
    results_board = finalist_board or leaderboard
    rounds = (
        list(Round.objects.filter(stage=Round.STAGE_FINAL).order_by("order", "id"))
        if finalist_board
        else list(Round.objects.order_by("order", "id"))
    )
    return render(
        request, "final_results.html",
        {"brand": brand, "leaderboard": results_board, "rounds": rounds,
         "is_final_stage": bool(finalist_board),
         "carryover_percent": brand.carryover_percent,
         "css_vars": serialize_palette(brand.palette),
         "generated_at": timezone.now()},
    )


def score_submit(request):
    """Idempotent upsert of a single judge input + recompute leaderboard snapshot."""
    if request.method != "POST":
        return JsonResponse({"error": "POST only"}, status=405)

    # The submitting judge is always the authenticated account (audit trail).
    # The old judge_email fallback was removed: no token system ever existed
    # behind it, so it was pure impersonation surface — any anonymous LAN
    # client could submit as any judge by typing their address. Anonymous posts
    # die on "missing judge" below; a stray judge_email in the payload is ignored.
    authed_judge = getattr(request.user, "judge_profile", None)
    if authed_judge is None and request.user.is_authenticated:
        # Self-heal: a manually created account can end up without its Judge
        # link (seed_event always links them). If the account's email matches an
        # unlinked Judge record, adopt it; otherwise scoring fails mid-event
        # with a confusing "missing judge" error.
        email = (request.user.email or "").strip().lower()
        if email:
            orphan = Judge.objects.filter(user__isnull=True, email__iexact=email).first()
            if orphan:
                orphan.user = request.user
                orphan.save(update_fields=["user"])
                authed_judge = orphan
    # One parse per request (was four): the envelope is validated before any
    # field is interpreted, so garbage bodies get an honest 400 instead of a
    # misleading "missing field" or a .get() crash on a non-object.
    try:
        data = _read_json(request)
    except ValueError:
        return JsonResponse({"error": "invalid request body"}, status=400)
    if authed_judge:
        judge = authed_judge
    elif request.user.is_authenticated:
        return JsonResponse(
            {"error": "no judge profile is linked to this account; ask an admin to link it in /manage/judges/"},
            status=400,
        )
    else:
        return JsonResponse({"error": "missing judge"}, status=400)

    round_id = data.get("round")
    candidate_id = data.get("candidate")
    value = data.get("value")

    if None in (round_id, candidate_id, value):
        return JsonResponse({"error": "missing field"}, status=400)

    try:
        rnd = Round.objects.get(pk=round_id)
        cand = Candidate.objects.get(pk=candidate_id)
    except (Round.DoesNotExist, Candidate.DoesNotExist, ValueError, TypeError):
        return JsonResponse({"error": "invalid round/candidate"}, status=404)

    if rnd.finalized:
        return JsonResponse({"error": "round is locked"}, status=400)

    # Two-stage mode: Stage 2 rounds are judged on the announced finalists only.
    # Single-stage events score every candidate in every round.
    if (
        current_brand().two_stage_enabled
        and rnd.stage == Round.STAGE_FINAL
        and not cand.is_finalist
    ):
        return JsonResponse(
            {"error": "candidate is not a finalist; finals scoring is restricted to the announced cast"},
            status=403,
        )

    # P0-1: per-round judge assignment. Empty judges list = all judges allowed.
    assigned = rnd.judges.all()
    if assigned.exists() and not assigned.filter(pk=judge.pk).exists():
        return JsonResponse({"error": "not assigned to this round"}, status=403)

    try:
        value_d = _to_decimal(value)
    except ValueError:
        return JsonResponse({"error": "invalid score value"}, status=400)
    # Range is per-round: min_score (default 0 = no floor) up to max_score.
    lo, hi = rnd.min_score, rnd.max_score
    if not (lo <= float(value_d) <= hi):
        return JsonResponse({"error": f"out of range ({lo}–{hi})"}, status=400)

    with transaction.atomic():
        # Capture the pre-update value: update_or_create applies `defaults` to
        # the instance, so comparing afterwards would always see new == new.
        existing = Score.objects.filter(
            round_field=rnd, candidate=cand, judge=judge
        ).first()
        old_value = existing.value if existing else None
        score, created = Score.objects.update_or_create(
            round_field=rnd, candidate=cand, judge=judge,
            defaults={"value": value_d},
        )
        # Stamp the audit trail only on an actual change (old != new).
        if not created and old_value is not None and not _is_same(old_value, value_d):
            score.edited_at = timezone.now()
            fields = ["edited_at"]
            # Only set edited_by when we have a real authenticated user.
            if request.user.is_authenticated:
                score.edited_by = request.user
                fields.append("edited_by")
            score.save(update_fields=fields)
        is_new = created

    leaderboard = compute_leaderboard()
    # Debounced fan-out to other devices; this judge's response carries the
    # fresh leaderboard synchronously either way. Broadcast failures are
    # reported (logged + dashboard banner), never absorbed silently — see
    # tabapp.broadcast for the delivery contract.
    schedule_broadcast(leaderboard)
    return JsonResponse({"ok": True, "created": is_new, "leaderboard": leaderboard})


def _read_json(request):
    """Parse the request body as a JSON object, or raise ``ValueError``.

    Form posts return ``request.POST.dict()``. For JSON bodies an empty
    payload is treated as {} (nothing sent — callers fairly report missing
    fields); malformed or non-object payloads raise ValueError so callers can
    answer 400 with an honest message instead of guessing from a silent {}.
    """
    import json
    if request.content_type == "application/json":
        raw = request.body or b""
        if not raw.strip():
            return {}
        try:
            data = json.loads(raw)
        except ValueError as exc:
            raise ValueError("malformed JSON body") from exc
        if not isinstance(data, dict):
            raise ValueError("JSON body must be an object")
        return data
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
@require_POST  # Round state must never change via GET (prefetch/link-preview safe).
def finalize_round(request, round_id):
    """Admin-only: lock or unlock a round's scores via an explicit `action`; never a blind toggle.

    An accidental unlock reopens scoring on a round that may already be judged;
    the UI confirms first, and an unknown/missing action changes nothing.
    """
    if not request.user.is_staff:
        msgs.error(request, "Staff only.")
        return redirect("tabapp:board")
    rnd = get_object_or_404(Round, pk=round_id)
    action = request.POST.get("action", "")
    if action == "lock":
        rnd.finalized = True
        verb = "locked"
    elif action == "unlock":
        rnd.finalized = False
        verb = "unlocked"
    else:
        msgs.error(request, "Unknown round action; nothing changed.")
        return redirect("tabapp:board")
    rnd.save(update_fields=["finalized"])
    if action == "lock":
        msgs.success(request, f"Round “{rnd.name}” locked; no further scores can be submitted.")
    else:
        msgs.warning(request, f"Round “{rnd.name}” unlocked; judges can score it again.")
    return redirect("tabapp:board")


@login_required
@require_POST  # Event-state change must never happen via GET.
def advance_finalists(request):
    """Admin-only: announce the top N Stage 1 candidates as Stage 2 finalists.

    Re-runnable until Stage 2 scoring starts; once any finalist has been
    scored in a finals round the cast is frozen (changing it mid-competition
    would invalidate scores already entered).
    """
    if not request.user.is_staff:
        msgs.error(request, "Staff only.")
        return redirect("tabapp:board")

    brand = current_brand()
    if not brand.two_stage_enabled:
        msgs.error(
            request,
            "Two-stage mode is off; enable it in Event Settings to announce finalists.",
        )
        return redirect("tabapp:board")

    final_rounds = Round.objects.filter(stage=Round.STAGE_FINAL)
    if final_rounds.exists() and Score.objects.filter(
        round_field__in=final_rounds
    ).exists():
        msgs.error(
            request,
            "Stage 2 scoring has already started; finalists are frozen. "
            "Reset Stage 2 scores before changing the cast.",
        )
        return redirect("tabapp:board")

    board = compute_leaderboard()
    if not board:
        msgs.error(request, "No active candidates to advance.")
        return redirect("tabapp:board")

    n = max(1, brand.finalist_count)
    advancing = {row["candidate"] for row in board[:n]}
    # The wipe + re-flag must be one transaction: a crash between the two
    # (or a DB error on the second update) would otherwise erase the
    # previously announced cast.
    with transaction.atomic():
        Candidate.objects.update(is_finalist=False)
        Candidate.objects.filter(pk__in=advancing).update(is_finalist=True)

    # Push the fresh cast to live boards right away — recomputed after the
    # flags land so rows carry updated is_finalist values. The board's
    # freshness poll stays as a backstop.
    schedule_broadcast(compute_leaderboard())

    names = ", ".join(row["name"] for row in board[:n])
    msgs.success(
        request,
        f"Finalists announced ({len(advancing)}): {names}. "
        + ("Stage 2 scoring is now open to them." if final_rounds.exists() else ""),
    )
    return redirect("tabapp:board")


def _assignable_judges():
    """Judge rows eligible for round assignment and progress tracking.

    Staff-linked rows (admin accounts that keep a Judge identity) are staff,
    not scoring judges — excluded from the round picker and the progress
    matrix so both stay honest about who is actually scoring. Their existing
    scores still count on the leaderboard via the Score log. Unlinked rows
    (user=None, seeded before accounts existed) stay visible.
    """
    return Judge.objects.filter(Q(user__isnull=True) | Q(user__is_staff=False))


@login_required
def admin_rounds(request):
    """Admin view to manage rounds."""
    if not request.user.is_staff:
        msgs.error(request, "Staff only.")
        return redirect("tabapp:board")
    
    if request.method == "POST":
        round_id = request.POST.get("id")
        name = (request.POST.get("name") or "").strip()
        description = request.POST.get("description", "")
        stage_s = str(request.POST.get("stage", Round.STAGE_PRELIM))
        stage = int(stage_s) if stage_s.isdigit() and int(stage_s) in dict(Round.STAGE_CHOICES) else Round.STAGE_PRELIM
        judge_ids = [int(j) for j in request.POST.getlist("judge_ids") if str(j).isdigit()]

        if not name:
            msgs.error(request, "Round name is required.")
            return redirect("tabapp:admin_rounds")

        # Parse numbers with friendly errors; a bad POST used to be assigned
        # raw and blow up (or silently store junk) on save. Blank min/order
        # fall back to 0; max_score is required.
        try:
            max_score = int(str(request.POST.get("max_score") or "").strip())
            min_score = int(str(request.POST.get("min_score") or "0").strip() or 0)
            order = int(str(request.POST.get("order") or "0").strip() or 0)
        except ValueError:
            msgs.error(request, "Max score, min score and order must be whole numbers.")
            return redirect("tabapp:admin_rounds")
        if min_score > max_score:
            msgs.error(request, f"Min score ({min_score}) cannot exceed max score ({max_score}).")
            return redirect("tabapp:admin_rounds")

        if round_id:
            rnd = get_object_or_404(Round, pk=_pk_or_404(round_id))
            rnd.name = name
            rnd.max_score = max_score
            rnd.min_score = min_score
            rnd.order = order
            rnd.description = description
            rnd.stage = stage
            rnd.save()
            # Re-filter through _assignable_judges so a crafted POST can't
            # assign a staff-linked row the picker no longer offers.
            rnd.judges.set(_assignable_judges().filter(pk__in=judge_ids))
        else:
            rnd = Round.objects.create(
                name=name, max_score=max_score, min_score=min_score, order=order,
                description=description, stage=stage,
            )
            if judge_ids:
                rnd.judges.set(_assignable_judges().filter(pk__in=judge_ids))
        return redirect("tabapp:admin_rounds")

    rounds = list(Round.objects.all())
    assigned_names = {
        str(r.id): (", ".join(j.name for j in r.judges.all()) or "All judges") for r in rounds
    }
    assigned_ids = {r.id: [j.pk for j in r.judges.all()] for r in rounds}
    # Full round data for the edit modal, as JSON so descriptions with quotes or
    # newlines survive the trip to JS without attribute-escaping hazards.
    rounds_json = {
        str(r.id): {
            "name": r.name, "max_score": r.max_score, "min_score": r.min_score,
            "order": r.order, "description": r.description, "stage": r.stage,
        }
        for r in rounds
    }
    # Next sequential order for the add-round modal (auto-numbering).
    next_order = (Round.objects.aggregate(m=Max("order"))["m"] or 0) + 1
    ctx = {"rounds": rounds, "judges": _assignable_judges(),
           "assigned_names": assigned_names, "assigned_ids_json": assigned_ids,
           "rounds_json": rounds_json, "next_order": next_order}
    if _setup_variant(request) == "C":
        from tabapp.setup_prototype import build_blueprint_data
        ctx["proto_c_data"] = build_blueprint_data()
        return render(request, "admin_rounds_proto_c.html", ctx)
    return render(request, "admin_rounds.html", ctx)


# Portrait uploads for candidates: size cap + real-image check. PIL's parser is
# the same one ImageField/MediaForm use; verify() catches truncated files too.
MAX_PHOTO_BYTES = 8 * 1024 * 1024


def _validate_upload_photo(photo, label="Photo"):
    """Return an error message for a bad image upload, or None when it's fine."""
    if photo.size > MAX_PHOTO_BYTES:
        return f"{label} is too large ({photo.size // (1024 * 1024)} MB). Keep it under {MAX_PHOTO_BYTES // (1024 * 1024)} MB."
    from PIL import Image, UnidentifiedImageError
    try:
        with Image.open(photo) as img:
            img.verify()
    except (UnidentifiedImageError, OSError, ValueError):
        return "That file is not a valid image (JPEG/PNG/WebP/GIF expected)."
    except Exception:
        return "That image could not be read."
    photo.seek(0)   # verify() consumed the stream; rewind before storage saves it
    return None


@login_required
def admin_candidates(request):
    """Admin view to manage candidates."""
    if not request.user.is_staff:
        msgs.error(request, "Staff only.")
        return redirect("tabapp:board")
    
    if request.method == "POST":
        candidate_id = request.POST.get("id")
        name = (request.POST.get("name") or "").strip()
        number_s = (request.POST.get("number") or "").strip()
        active = request.POST.get("active", "true") == "true"
        photo = request.FILES.get("photo")
        remove_photo = request.POST.get("photo_remove") == "on"

        if not name or not number_s:
            msgs.error(request, "Candidate name and number are required.")
            return redirect("tabapp:admin_candidates")
        try:
            number = int(number_s)
        except ValueError:
            msgs.error(request, f"Candidate number must be a whole number (got {number_s!r}).")
            return redirect("tabapp:admin_candidates")

        duplicate = Candidate.objects.filter(number=number)
        if candidate_id:
            duplicate = duplicate.exclude(pk=_pk_or_404(candidate_id))
        if duplicate.exists():
            taken = duplicate.first()
            msgs.error(request, f"Candidate number {number} is already used by {taken.name}. Pick a different number.")
            return redirect("tabapp:admin_candidates")

        # Validate the photo BEFORE touching anything, so one bad field changes
        # nothing (same atomicity rule as user_settings). Direct attribute
        # assignment on an ImageField does not validate, hence the explicit PIL
        # check; a plain-text file must never land in media/candidates/.
        if photo:
            photo_err = _validate_upload_photo(photo)
            if photo_err:
                msgs.error(request, photo_err)
                return redirect("tabapp:admin_candidates")

        try:
            if candidate_id:
                cand = get_object_or_404(Candidate, pk=_pk_or_404(candidate_id))
                old_photo = cand.photo   # handle kept so a replaced file can be dropped from disk
                cand.name = name
                cand.number = number
                cand.active = active
                if photo:
                    cand.photo = photo
                elif remove_photo and cand.photo:
                    cand.photo.delete(save=False)   # drop the file from disk too
                    cand.photo = None
                cand.save()
                if photo and old_photo and old_photo.name != cand.photo.name:
                    old_photo.delete(save=False)    # replace: previous portrait no longer referenced
            else:
                cand = Candidate.objects.create(name=name, number=number, active=active)
                if photo:
                    cand.photo = photo
                    cand.save()
        except IntegrityError:
            # Backstop for races; the friendly check above handles normal use.
            msgs.error(request, f"Candidate number {number} is already taken.")
        return redirect("tabapp:admin_candidates")
    
    candidates = list(Candidate.objects.all())
    # Next sequential number for the add-candidate modal (auto-numbering).
    next_number = (Candidate.objects.aggregate(m=Max("number"))["m"] or 0) + 1
    ctx = {"candidates": candidates, "next_number": next_number}
    if _setup_variant(request) == "B":
        ctx["proto_b_data"] = {
            "used": {str(c.number): c.name for c in candidates},
            "next_number": next_number,
            "total": len(candidates),
            "active": sum(1 for c in candidates if c.active),
        }
        return render(request, "admin_candidates_proto_b.html", ctx)
    return render(request, "admin_candidates.html", ctx)


@login_required
def export_scores(request):
    """Export all scores to CSV."""
    if not request.user.is_staff:
        msgs.error(request, "Staff only.")
        return redirect("tabapp:board")
    
    from django.http import HttpResponse
    import csv
    from io import StringIO
    
    output = StringIO()
    writer = csv.writer(output)
    writer.writerow(["Candidate", "Number", "Round", "Judge", "Score", "Created", "Edited"])
    
    for score in Score.objects.select_related("candidate", "round_field", "judge").all():
        writer.writerow([
            score.candidate.name,
            score.candidate.number,
            score.round_field.name,
            score.judge.name,
            str(score.value),
            str(score.created_at.date()) if score.created_at else "",
            str(score.edited_at.date()) if score.edited_at else "",
        ])
    
    response = HttpResponse(content_type="text/csv")
    response["Content-Disposition"] = f"attachment; filename=tabulation_scores_{timezone.now().strftime('%Y%m%d')}.csv"
    response.write(output.getvalue())
    return response


@login_required
def reset_scores(request):
    """Reset all scores (admin only)."""
    if not request.user.is_staff:
        msgs.error(request, "Staff only.")
        return redirect("tabapp:board")
    
    if request.method == "POST":
        Score.objects.all().delete()
        # A reset wipes the competition state too: no cast survives a reset.
        Candidate.objects.update(is_finalist=False)
        # Fan out the zeroed board so screens don't linger on ghost scores;
        # the freshness poll stays as a backstop.
        schedule_broadcast(compute_leaderboard())
        msgs.success(request, "All scores have been reset.")
    return redirect("tabapp:admin_dashboard")


@login_required
def admin_dashboard(request):
    """Admin dashboard with stats."""
    if not request.user.is_staff:
        msgs.error(request, "Staff only.")
        return redirect("tabapp:board")
    
    judge_count = Judge.objects.count()
    round_count = Round.objects.count()
    candidate_count = Candidate.objects.count()
    
    ctx = {
        "judge_count": judge_count,
        "round_count": round_count,
        "candidate_count": candidate_count,
        # Broadcast health for the failure banner; healthy = no banner.
        "broadcast_health": health(),
    }
    if _setup_variant(request) == "A":
        from tabapp.setup_prototype import build_readiness
        ctx["proto_a"] = build_readiness()
        return render(request, "admin_dashboard_proto_a.html", ctx)
    return render(request, "admin_dashboard.html", ctx)


@login_required
def admin_progress(request):
    """Judge coverage matrix: who has scored how much in each round.

    The live-event control-room view: at a glance you can see which judges
    are done, which are behind, and how many candidates remain unscored.
    Each cell shows `scored / active candidates` for one (judge, round);
    green means the judge has scored every active candidate that round.
    """
    if not request.user.is_staff:
        msgs.error(request, "Staff only.")
        return redirect("tabapp:board")

    from django.db.models import Count

    # Staff-linked Judge rows are excluded (see _assignable_judges): admins
    # are not scoring judges, and the matrix is the event-night coverage view.
    judges = list(_assignable_judges().order_by("name"))
    rounds = list(Round.objects.order_by("order", "id"))
    active_count = Candidate.objects.filter(active=True).count()

    # Coverage counts only the active cast: both the numerator and the
    # denominator describe the same roster, so a withdrawn candidate's old
    # score can never inflate a cell to "9 / 8" or paint a false green.
    active_scores = Score.objects.filter(candidate__active=True)
    scored = {
        (row["judge_id"], row["round_field_id"]): row["n"]
        for row in active_scores.values("judge_id", "round_field_id").annotate(n=Count("id"))
    }
    totals = {
        row["judge_id"]: row["n"]
        for row in active_scores.values("judge_id").annotate(n=Count("id"))
    }
    # Last activity per judge: latest created/edited timestamp across their scores.
    last_activity = {}
    for row in Score.objects.values("judge_id", "created_at", "edited_at"):
        when = row["edited_at"] or row["created_at"]
        prev = last_activity.get(row["judge_id"])
        if prev is None or when > prev:
            last_activity[row["judge_id"]] = when

    rows = []
    for judge in judges:
        cells = []
        for rnd in rounds:
            n = scored.get((judge.id, rnd.id), 0)
            if n == 0:
                level, label = "none", "-"
            elif active_count and n >= active_count:
                level, label = "full", str(n)
            else:
                level, label = "part", f"{n} / {active_count}"
            cells.append({"level": level, "label": label})
        rows.append({
            "judge": judge,
            "cells": cells,
            "total": totals.get(judge.id, 0),
            "last": last_activity.get(judge.id),
        })

    ctx = {"rows": rows, "rounds": rounds, "active_count": active_count}
    if _setup_variant(request) == "D":
        from tabapp.setup_prototype import build_fairness
        ctx["proto_d"] = build_fairness()
        return render(request, "admin_progress_proto_d.html", ctx)
    return render(request, "admin_progress.html", ctx)


ACTIVITY_FEED_LIMIT = 100


@login_required
def admin_activity(request):
    """Recent score activity feed: the audit trail for dispute resolution.

    Every row is one judge input with its last-touch timestamp (edits count
    as activity), newest first, capped at ACTIVITY_FEED_LIMIT rows.
    """
    if not request.user.is_staff:
        msgs.error(request, "Staff only.")
        return redirect("tabapp:board")

    scores = list(Score.objects.select_related("judge", "candidate", "round_field").all())
    # Sort by last touch (edited_at wins over created_at), newest first.
    scores.sort(key=lambda s: s.edited_at or s.created_at, reverse=True)

    rows = [
        {
            "score": s,
            "touched": s.edited_at or s.created_at,
            "was_edited": bool(s.edited_at),
        }
        for s in scores[:ACTIVITY_FEED_LIMIT]
    ]
    return render(request, "admin_activity.html", {
        "rows": rows,
        "total": len(scores),
        "limit": ACTIVITY_FEED_LIMIT,
    })


@login_required
def admin_judges(request):
    """Admin view to manage judges."""
    if not request.user.is_staff:
        msgs.error(request, "Staff only.")
        return redirect("tabapp:board")
    
    if request.method == "POST":
        from tabapp.models import User
        judge_id = request.POST.get("id")
        name = (request.POST.get("name") or "").strip()
        email = (request.POST.get("email") or "").strip()
        password = request.POST.get("password", "")
        # Role drives both account flags: admins get role + is_staff (every
        # staff gate checks is_staff, login routing accepts either). Anything
        # unrecognized falls back to judge — a crafted POST can't invent roles.
        role = request.POST.get("role", User.ROLE_JUDGE)
        if role not in (User.ROLE_ADMIN, User.ROLE_JUDGE):
            role = User.ROLE_JUDGE
        # Login username: explicit form field; falls back to the email when blank.
        login_name = (request.POST.get("username") or "").strip() or email

        if not name or not email:
            msgs.error(request, "Judge name and email are required.")
            return redirect("tabapp:admin_judges")

        # Friendly duplicate checks (Judge.email and User.username are both unique).
        problems = []
        dup = Judge.objects.filter(email=email)
        if judge_id:
            dup = dup.exclude(pk=_pk_or_404(judge_id))
        if dup.exists():
            problems.append("that email is already used by another judge")
        dup_users = User.objects.filter(username=login_name)
        if judge_id:
            linked_user_id = Judge.objects.filter(pk=_pk_or_404(judge_id)).values_list("user_id", flat=True).first()
            dup_users = dup_users.exclude(pk=linked_user_id)
        if dup_users.exists():
            problems.append(f'the login username "{login_name}" is already taken')
        if problems:
            msgs.error(request, "Cannot save judge: " + "; ".join(problems) + ".")
            return redirect("tabapp:admin_judges")

        if not judge_id and not password:
            msgs.error(
                request,
                "A password is required for a new judge; without one the account cannot log in.",
            )
            return redirect("tabapp:admin_judges")

        try:
            if judge_id:
                # Update existing judge
                judge = get_object_or_404(Judge, pk=_pk_or_404(judge_id))
                # Self-lockout guard: an account may edit its own name/email/
                # password, but never demote or promote itself — that's how a
                # staff operator would lock themselves out mid-event.
                if judge.user and judge.user.pk == request.user.pk and role != judge.user.role:
                    msgs.error(request, "You cannot change your own role.")
                    return redirect("tabapp:admin_judges")
                # An entry with no login account can't hold a role: granting
                # Admin would be silently dropped (the old bug). Require a
                # password so the save creates the account instead. Name/email
                # edits at judge level are fine without one — the row simply
                # stays unlinked; any password links it with the chosen role.
                if not judge.user and not password and role == User.ROLE_ADMIN:
                    msgs.error(
                        request,
                        f"{judge.name} has no login account yet — set a password to create one with the Admin role.",
                    )
                    return redirect("tabapp:admin_judges")
                judge.name = name
                judge.email = email
                # Judge row + login account are one unit of work: a failure
                # between them must not leave a half-saved pair.
                with transaction.atomic():
                    judge.save()
                    # Update linked user if exists
                    if judge.user:
                        user = judge.user
                        user.username = login_name
                        user.role = role
                        user.is_staff = (role == User.ROLE_ADMIN)
                        if password:
                            user.set_password(password)
                        user.save()
                    else:
                        # First save for an unlinked entry: create the login
                        # account with the chosen role and link it, so the role
                        # pick actually takes effect.
                        user = User.objects.create_user(
                            username=login_name,
                            email=email,
                            password=password,
                            role=role,
                            is_staff=(role == User.ROLE_ADMIN),
                        )
                        judge.user = user
                        judge.save()
            else:
                # Create new account with linked identity (tabapp.User;
                # auth.User is swapped out). Role Admin = additional staff
                # operator; never a superuser — the app's /manage/ pages are
                # all they need, and Django's console stays untouched.
                # Account + Judge row share one transaction: a failure between
                # them used to leave an orphan account no page could manage.
                with transaction.atomic():
                    user = User.objects.create_user(
                        username=login_name,
                        email=email,
                        password=password,
                        role=role,
                        is_staff=(role == User.ROLE_ADMIN),
                    )
                    Judge.objects.create(name=name, email=email, user=user)
        except IntegrityError:
            msgs.error(request, "A judge with that email or login username already exists.")
        return redirect("tabapp:admin_judges")
    
    judges = list(Judge.objects.select_related("user").all())
    return render(request, "admin_judges.html", {"judges": judges})


def generate_password():
    """Readable random password for handover (e.g. "bajici72").

    Three syllables + two digits, no ambiguous glyphs (0/o, 1/l/i) so it
    survives being read over chat or on a printed slip.
    """
    consonants = "bcdfghjklmnpqrstvwxyz"
    vowels = "aeiou"
    syllables = "".join(
        secrets.choice(consonants) + secrets.choice(vowels) for _ in range(3)
    )
    digits = "".join(secrets.choice("23456789") for _ in range(2))
    return syllables + digits


@login_required
def reset_judge_password(request, judge_id):
    """Admin-side password recovery for a judge who forgot their login.

    Django stores passwords one-way hashed, so the *current* password can
    never be shown to anyone — not even staff. The closest safe equivalent:
    set a new one (typed by the admin or auto-generated when left blank)
    and show it exactly once here so it can be handed over. Judges cannot
    change their own passwords, so this reset is also how a judge's
    password is rotated later — run it again with a new value.
    """
    if not request.user.is_staff:
        msgs.error(request, "Staff only.")
        return redirect("tabapp:board")
    if request.method != "POST":
        return redirect("tabapp:admin_judges")

    judge = get_object_or_404(Judge.objects.select_related("user"), pk=judge_id)
    user = judge.user
    if user is None:
        msgs.error(request, f"Judge “{judge.name}” has no linked login account to reset.")
        return redirect("tabapp:admin_judges")

    new_password = request.POST.get("password", "")
    generated = not new_password
    if generated:
        new_password = generate_password()
    else:
        try:
            validate_password(new_password, user)
        except ValidationError as exc:
            msgs.error(request, "Cannot set that password: " + " ".join(exc.messages))
            return redirect("tabapp:admin_judges")

    user.set_password(new_password)
    user.save()
    if generated:
        # Show the generated password once; a typed one is never echoed back.
        msgs.success(
            request,
            f"New password for {judge.name} ({user.username}): {new_password} "
            "— share it once; run this Reset again to rotate it later.",
        )
    else:
        msgs.success(request, f"Password updated for {judge.name} ({user.username}).")
    return redirect("tabapp:admin_judges")


def _theme_palette_from_post(post):
    """Collect the six swatch inputs from a theme form.

    Returns (palette, None) when every key holds a valid 3/6-digit hex color
    (normalized to lowercase), or (None, error_message) on the first bad one.
    """
    palette = {}
    for key in THEME_PALETTE_KEYS:
        value = (post.get(f"pal_{key}") or "").strip().lower()
        if not HEX_COLOR_RE.match(value):
            return None, f"'{key}' must be a hex color like #1f6feb."
        if len(value) == 4:  # expand shorthand (#abc → #aabbcc) so the
            value = "#" + "".join(ch * 2 for ch in value[1:])  # <input type=color> round-trips safely
        palette[key] = value
    return palette, None


@login_required
def admin_settings(request):
    """Admin view for brand settings and theme."""
    if not request.user.is_staff:
        msgs.error(request, "Staff only.")
        return redirect("tabapp:board")
    
    brand = current_brand()
    
    if request.method == "POST":
        # Theme manager: every row form (create/update/delete/apply) carries
        # theme_action; the event-identity and logo forms don't, so the three
        # branches stay mutually exclusive on one route.
        if "theme_action" in request.POST:
            action = request.POST.get("theme_action")
            if action == "create":
                name = (request.POST.get("theme_name") or "").strip()[:60]
                palette, err = _theme_palette_from_post(request.POST)
                if not name:
                    msgs.error(request, "Theme name is required.")
                elif err:
                    msgs.error(request, err)
                elif ColorTheme.objects.filter(name=name).exists():
                    msgs.error(request, f"A theme named '{name}' already exists.")
                else:
                    ColorTheme.objects.create(name=name, palette=palette)
                    msgs.success(
                        request,
                        f"Theme '{name}' created — press Apply to put it on the event.",
                    )
            elif action == "update":
                theme = get_object_or_404(ColorTheme, pk=_pk_or_404(request.POST.get("theme_id")))
                name = (request.POST.get("theme_name") or "").strip()[:60]
                palette, err = _theme_palette_from_post(request.POST)
                if not name:
                    msgs.error(request, "Theme name is required.")
                elif err:
                    msgs.error(request, err)
                elif ColorTheme.objects.filter(name=name).exclude(pk=theme.pk).exists():
                    msgs.error(request, f"A theme named '{name}' already exists.")
                else:
                    theme.name = name
                    theme.palette = palette
                    theme.save()
                    msgs.success(request, f"Theme '{name}' updated.")
            elif action == "apply":
                theme = get_object_or_404(ColorTheme, pk=_pk_or_404(request.POST.get("theme_id")))
                # Shape guard: Apply copies the theme's palette onto the brand;
                # a hand-mangled DB row must not poison every render. The copy
                # (not a reference) keeps Brand.palette the source of truth and
                # makes deleting the theme later delete-safe.
                palette = theme.palette if isinstance(theme.palette, dict) else None
                if not palette or not all(isinstance(v, str) for v in palette.values()):
                    msgs.error(request, "That theme's palette is malformed; nothing was applied.")
                else:
                    brand.palette = dict(palette)
                    brand.save(update_fields=["palette"])
                    msgs.success(request, f"Applied theme '{theme.name}' to the event brand.")
            elif action == "delete":
                theme = get_object_or_404(ColorTheme, pk=_pk_or_404(request.POST.get("theme_id")))
                deleted_name = theme.name
                theme.delete()  # no FK: the live brand palette is untouched
                msgs.success(request, f"Theme '{deleted_name}' deleted; the event palette is untouched.")
        # Handle event identity (name / slogan / board visibility)
        elif "pageant_name" in request.POST:
            name = (request.POST.get("pageant_name") or "").strip()
            slogan = (request.POST.get("slogan") or "").strip()[:200]
            board_public = request.POST.get("board_public") == "on"
            # Two-stage mode toggle (checkbox: present+checked = on). Most
            # events run a single stage, so this is opt-in.
            two_stage = request.POST.get("two_stage_enabled") == "on"
            # Validate the two-stage knobs BEFORE writing anything: a malformed
            # or out-of-range number is reported honestly and nothing is saved
            # (same atomicity rule as user_settings / candidate photos).
            errors = []
            try:
                fc = int(request.POST.get("finalist_count", brand.finalist_count))
                if not 1 <= fc <= 50:
                    errors.append("Finalist count must be between 1 and 50.")
            except (TypeError, ValueError):
                errors.append("Finalist count must be a whole number.")
                fc = brand.finalist_count
            try:
                cp = int(request.POST.get("carryover_percent", brand.carryover_percent))
                if not 0 <= cp <= 100:
                    errors.append("Carryover percent must be between 0 and 100.")
            except (TypeError, ValueError):
                errors.append("Carryover percent must be a whole number.")
                cp = brand.carryover_percent
            if errors:
                for err in errors:
                    msgs.error(request, err)
                return redirect("tabapp:admin_settings")
            if name:  # never blank out the event name; keep the previous one
                brand.pageant_name = name[:120]
            brand.slogan = slogan
            brand.board_public = board_public
            brand.two_stage_enabled = two_stage
            brand.finalist_count = fc
            brand.carryover_percent = cp
            brand.save()
            msgs.success(request, "Event settings saved!")
        # Handle logo upload (validated like every other image upload).
        elif "logo" in request.FILES:
            logo = request.FILES["logo"]
            logo_err = _validate_upload_photo(logo, label="Logo")
            if logo_err:
                msgs.error(request, logo_err)
                return redirect("tabapp:admin_settings")
            brand.logo = logo
            brand.save()
            msgs.success(request, "Logo updated!")
        
        return redirect("tabapp:admin_settings")

    # Chips are pre-built as (key, value) pairs: hyphenated keys like
    # "surface-2" can't be reached by dot lookup in a template.
    themes = [{"theme": t, "chips": t.palette_items()} for t in ColorTheme.objects.all()]
    return render(request, "admin_settings.html", {"brand": brand, "themes": themes})


@login_required
def upload_background(request):
    """Save a full-bleed background image for the live board."""
    if request.method != "POST":
        return JsonResponse({"error": "POST only"}, status=405)
    if not request.user.is_staff:
        return JsonResponse({"error": "Staff only"}, status=403)
    f = request.FILES.get("background")
    if not f:
        return JsonResponse({"error": "no file"}, status=400)
    upload_err = _validate_upload_photo(f, label="Background")
    if upload_err:
        return JsonResponse({"error": upload_err}, status=400)
    brand = current_brand()
    brand.background = f
    brand.save(update_fields=["background"])
    return JsonResponse(
        {"ok": True, "url": request.build_absolute_uri(brand.background.url)}
    )


@login_required
def delete_judge(request, judge_id):
    """Delete a judge. DELETE only: any other method is rejected so a stray
    link prefetch / <img> can never destroy data."""
    if not request.user.is_staff:
        return JsonResponse({"error": "Staff only"}, status=403)
    if request.method != "DELETE":
        resp = JsonResponse({"error": "Method not allowed"}, status=405)
        resp["Allow"] = "DELETE"
        return resp
    judge = get_object_or_404(Judge, pk=judge_id)
    # Self-lockout guard: never let an operator delete the account they are
    # signed in with (their session dies mid-event), and never touch the root
    # superuser from here — it is recovered via the console/CLI, not this page.
    if judge.user and judge.user.pk == request.user.pk:
        return JsonResponse({"error": "You cannot delete your own account."}, status=403)
    if judge.user and judge.user.is_superuser:
        return JsonResponse({"error": "The root admin account cannot be deleted here."}, status=403)
    # Delete linked user if exists
    if judge.user:
        judge.user.delete()
    judge.delete()
    return JsonResponse({"ok": True})


@login_required
def delete_candidate(request, candidate_id):
    """Delete a candidate (and their portrait from disk, if any). DELETE only."""
    if not request.user.is_staff:
        return JsonResponse({"error": "Staff only"}, status=403)
    if request.method != "DELETE":
        resp = JsonResponse({"error": "Method not allowed"}, status=405)
        resp["Allow"] = "DELETE"
        return resp
    candidate = get_object_or_404(Candidate, pk=candidate_id)
    if candidate.photo:
        candidate.photo.delete(save=False)
    candidate.delete()
    return JsonResponse({"ok": True})


@login_required
def delete_round(request, round_id):
    """Delete a round. DELETE only."""
    if not request.user.is_staff:
        return JsonResponse({"error": "Staff only"}, status=403)
    if request.method != "DELETE":
        resp = JsonResponse({"error": "Method not allowed"}, status=405)
        resp["Allow"] = "DELETE"
        return resp
    round_obj = get_object_or_404(Round, pk=round_id)
    round_obj.delete()
    return JsonResponse({"ok": True})
