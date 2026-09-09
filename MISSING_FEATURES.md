# Missing Features & Gaps — Implementation Spec

## Priority: Before pageant day (P0)

---

### P0-1: Per-round judge assignment

**Problem:** Any authenticated judge can score any open round. The original design called for "per-round judge pools" so only assigned judges can score each round.

**Current model gap:** `Judge` has no link to `Round`. The `Score` model's unique constraint is `(round_field, candidate, judge)` — it prevents duplicate scores but doesn't prevent an unassigned judge from scoring a round.

**Implementation:**

Add a ManyToManyField on `Round`:

```python
# tabapp/models.py — inside Round class
judges = models.ManyToManyField(
    "Judge", blank=True,
    help_text="Judges allowed to score this round. Empty = all judges.",
)
```

Then in `score_submit` (views.py), add a guard after resolving `rnd` and `judge`:

```python
if rnd.judges.exists() and judge not in rnd.judges.all():
    return JsonResponse({"error": "not assigned to this round"}, status=403)
```

And in `round_scores` (views.py), filter candidates by assigned judges if needed, or just let the round page show all candidates but only accept scores from assigned judges.

**Admin:** Enable `judges` field in `RoundAdmin.list_display` and add it to `fieldsets`.

**Migration:** `python manage.py makemigrations` then `migrate`.

---

### P0-2: Production hardening (SECRET_KEY + DEBUG)

**Problem:** Default settings use a known placeholder secret key and debug mode on.

**Fix — server-side, not code change:**

On the Windows server, before first run:

```powershell
# Generate a real secret key
python -c "from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())"
# Copy the output and set it in .env:
# DJANGO_SECRET_KEY=<output>
# DJANGO_DEBUG=0
```

Add to `.env` on the server:
```
DJANGO_SECRET_KEY=<32-char random string>
DJANGO_DEBUG=0
```

The `.env` file is gitignored so it won't leak to GitHub.

---

### P0-3: LAN integration test with real hardware

**Checklist — run before event day:**

1. Start the server on Windows: `python manage.py runserver 0.0.0.0:2026`
2. From a tablet on the same LAN, open `http://<server-ip>:2026/login/`
3. Log in as a judge account → verify score_home renders
4. Submit scores for one round → verify redirect to score_home with success message
5. Open `http://<server-ip>:2026/board/` from a second device (staff) → verify leaderboard shows submitted scores
6. Verify the board updates in real-time when a judge submits (WebSocket push)
7. Lock a round via admin → verify judge is redirected away and API returns 400
8. Unlock the round → verify judge can score again
9. Test on both Chrome and Edge (Windows tablet) and Safari/Chrome (iPad)

**Expected failures to watch for:**
- WebSocket fails behind a corporate proxy/firewall (rare on LAN but possible)
- SQLite WAL mode not supported by older sqlite3 versions (< 3.7.x) — check with `python -c "import sqlite3; print(sqlite3.sqlite_version)"`
- Static files not served correctly if `STATIC_ROOT` isn't collected (`python manage.py collectstatic --noinput`)

---

## Priority: Before or during event (P1)

---

### P1-1: Data export / backup

**Problem:** No way to export scores or back up the database. A corrupted SQLite file means total data loss.

**Implementation — export view:**

```python
# tabapp/views.py
import csv, io
from django.contrib.admin.views.decorators import staff_member_required

@staff_member_required
def export_scores(request):
    rounds = list(Round.objects.all().order_by("order"))
    candidates = list(Candidate.objects.filter(active=True).order_by("number"))
    judges = list(Judge.objects.all())

    response = HttpResponse(content_type="text/csv")
    response["Content-Disposition"] = 'attachment; filename="scores.csv"'

    writer = csv.writer(response)
    # Header: candidate, judge, round1, round2, ...
    writer.writerow(["candidate", "name"] + [r.name for r in rounds])
    for cand in candidates:
        row = [cand.number, cand.name]
        for rnd in rounds:
            scores = Score.objects.filter(candidate=cand, round_field=rnd)
            if scores.exists():
                avg = sum(float(s.value) for s in scores) / scores.count()
                row.append(f"{avg:.3f}")
            else:
                row.append("")
        writer.writerow(row)
    return response
```

Add to `tabapp/urls.py`:
```python
path("admin/export/", export_scores, name="export-scores"),
```

**Backup procedure (document in README):**
```bash
# Before each event day, copy the database:
cp db.sqlite3 db.sqlite3.bak.$(date +%Y%m%d)
```

---

### P1-2: Reset all scores action

**Problem:** If scoring goes wrong mid-event, there's no easy way to clear scores without using Django admin (which requires logging in and navigating multiple screens).

**Implementation — admin action:**

```python
# tabapp/admin.py — inside ScoreAdmin class
actions = ["clear_all_scores"]

@admin.action(description="Clear all scores (keeps rounds and candidates)")
def clear_all_scores(modeladmin, request, queryset):
    from tabapp.models import Score
    Score.objects.all().delete()
    return HttpResponse("All scores cleared.")
```

Add a button on the board page for admins:
```html
<!-- board.html — inside the wrap div, before the table -->
{% if user.is_staff %}
<div class="card">
  <form method="post" action="{% url 'tabapp:reset-scores' %}"
        onsubmit="return confirm('Clear ALL scores? This cannot be undone.')">
    {% csrf_token %}
    <button class="btn btn-danger" type="submit">Reset all scores</button>
  </form>
</div>
{% endif %}
```

Add the URL and view:
```python
# views.py
@login_required
def reset_scores(request):
    if not request.user.is_staff:
        return redirect("tabapp:login")
    Score.objects.all().delete()
    msgs.success(request, "All scores cleared.")
    return redirect("tabapp:board")
```

---

### P1-3: MCP server dependency note

**Problem:** `mcp_server/` requires the `fastmcp` package which is not in the default Python environment.

**Fix — document in README:**
```markdown
## MCP Branding Server (optional)

To use the AI-driven branding tool:
```bash
pip install fastmcp
python -m mcp_server.run
```

Run alongside Django on the same machine. The server exposes tools to an AI agent
for setting pageant name, palette colors, and logo without touching the Django admin.
