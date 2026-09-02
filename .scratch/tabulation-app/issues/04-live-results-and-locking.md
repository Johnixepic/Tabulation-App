Type: grilling
Status: resolved
Frontier: yes

## Question

Two linked decisions about the live leaderboard and finalization:

1. **Visibility**: Is the live results board shown to *everyone on the LAN* (public, e.g. on a big screen) or *locked to staff/admin*?
2. **Locking**: Can grand totals be **locked once finalized** (so scores stop changing / results are published), and who may lock or unlock? Should scoring continue after a lock (e.g. for a tie-break round)?

This shapes permissions, visibility rules, and the "finalized" state in the data model.

## Answer

Resolved interactively with the user.

**Visibility**: staff-only board — only admin sees it (hidden from audience).

**Locking**: admin lock/unlock; reopen allowed specifically for tie-break rounds (ties are expected given the data). Unlock is admin-only, not staff.

**Score modification UX**:
- Judges can freely edit their scores with no friction.
- **Submit confirmation**: a review-and-confirm step before submitting (score list shown + 'Review & Submit / Cancel').
- **Post-submit edits**: allowed but trigger a light warning and are recorded in an audit trail (who changed it and when), which works because each judge is a unique identity from #02.
