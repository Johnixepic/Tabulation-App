# Ticket #17 — Empty-state UI on live board

## Context
When no scores exist yet, `board.js` renders an empty `<tbody>` which looks
broken. The board should show a friendly "No scores yet" message instead.

## Acceptance criteria
- [ ] When leaderboard is empty or has no rows, board shows "No scores yet" placeholder
- [ ] After scores are submitted, the table renders normally
- [ ] Placeholder text matches the app's visual style (muted color, centered)

## Implementation notes
In `tabapp/static/tabapp/js/board.js`, in the `render()` function, add:
```javascript
if (!data.leaderboard || data.leaderboard.length === 0) {
  boardEl.innerHTML = '<tr><td colspan="100%" class="muted">No scores yet</td></tr>';
  return;
}
```

## Files to touch
- `tabapp/static/tabapp/js/board.js`
