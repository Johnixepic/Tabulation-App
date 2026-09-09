# Ticket #10 — Per-round judge assignment

## Context
Currently any authenticated judge can score any open round. The original design
called for per-round judge pools so only assigned judges can submit scores for
a given round. This ticket implements that restriction.

## Acceptance criteria
- [ ] `Round` model gains a `judges = ManyToManyField("Judge", blank=True)` field
- [ ] A round with no assigned judges → any judge can score it (backward compatible)
- [ ] A round with assigned judges → only those judges can submit scores; others get 403
- [ ] `score_submit` view rejects unassigned judges with `{"error": "not assigned to this round"}`
- [ ] `round_scores` view still renders for assigned judges; unassigned judges see score-home
- [ ] `RoundAdmin` exposes the `judges` field in the change form
- [ ] Migration runs cleanly: `python manage.py makemigrations` + `migrate`
- [ ] Existing scores are unaffected (no data loss)

## Implementation notes
1. Add field to `tabapp/models.py` inside `class Round`:
   ```python
   judges = models.ManyToManyField("Judge", blank=True,
       help_text="Judges allowed to score this round. Empty = all judges.")
   ```
2. In `tabapp/views.py`, after resolving `rnd` and `judge` in `score_submit`, add:
   ```python
   if rnd.judges.exists() and judge not in rnd.judges.all():
       return JsonResponse({"error": "not assigned to this round"}, status=403)
   ```
3. In `tabapp/admin.py`, add `judges` to `RoundAdmin.fieldsets`.
4. Run migrations.

## Files to touch
- `tabapp/models.py`
- `tabapp/views.py`
- `tabapp/admin.py`
- new migration file (auto-generated)
