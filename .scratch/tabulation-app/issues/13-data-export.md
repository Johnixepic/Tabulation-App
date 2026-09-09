# Ticket #13 — Score export (CSV) + backup procedure

## Context
There is no way to export scores or back up the database. If SQLite corrupts,
all data is lost. A CSV export lets staff archive results; a documented backup
procedure prevents data loss.

## Acceptance criteria
- [ ] Staff-only `/admin/export/` view downloads a CSV with columns: candidate number, name, then one column per round (avg score)
- [ ] Empty cells for candidates who haven't been scored in a round
- [ ] Rounds ordered by `Round.order`
- [ ] Candidates ordered by `Candidate.number`
- [ ] Backup procedure documented in README or a standalone note

## Implementation notes
Add to `tabapp/views.py`:
```python
import csv, io
from django.contrib.admin.views.decorators import staff_member_required
from django.http import HttpResponse

@staff_member_required
def export_scores(request):
    rounds = list(Round.objects.all().order_by("order"))
    candidates = list(Candidate.objects.filter(active=True).order_by("number"))
    response = HttpResponse(content_type="text/csv")
    response["Content-Disposition"] = 'attachment; filename="scores.csv"'
    writer = csv.writer(response)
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
path("admin/export/", views.export_scores, name="export-scores"),
```

## Files to touch
- `tabapp/views.py`
- `tabapp/urls.py`
- `README.md` (add backup procedure)
