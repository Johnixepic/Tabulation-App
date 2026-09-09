# Ticket #14 — Reset all scores button (staff-only)

## Context
If scoring goes wrong mid-event, staff have no quick way to clear all scores
without navigating Django admin. A one-click reset button on the board page
saves time and reduces panic.

## Acceptance criteria
- [ ] Board page shows a "Reset all scores" button visible only to staff
- [ ] Clicking the button shows a `confirm()` dialog: "Clear ALL scores? This cannot be undone."
- [ ] Confirming clears all Score records and redirects back to board with a success message
- [ ] Non-staff users never see the button
- [ ] Rounds and candidates are NOT deleted — only scores

## Implementation notes
1. Add view to `tabapp/views.py`:
   ```python
   @login_required
   def reset_scores(request):
       if not request.user.is_staff:
           return redirect("tabapp:login")
       Score.objects.all().delete()
       msgs.success(request, "All scores cleared.")
       return redirect("tabapp:board")
   ```
2. Add URL to `tabapp/urls.py`:
   ```python
   path("admin/reset-scores/", views.reset_scores, name="reset-scores"),
   ```
3. Add button to `tabapp/templates/board.html` (inside `.wrap`, before the table):
   ```html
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

## Files to touch
- `tabapp/views.py`
- `tabapp/urls.py`
- `tabapp/templates/board.html`
