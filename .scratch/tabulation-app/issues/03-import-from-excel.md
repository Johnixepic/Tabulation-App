Type: grilling
Status: resolved
Frontier: yes

## Question

Should the app **import existing candidates and the judge list from `Miss Totolan.xlsx`** (so you don't re-type them), or should it **start empty**? If import is wanted, which fields matter (candidate number/name/email, judge email) and should imports be one-time or re-syncable?

This is a build-prep task once decided — not a blocking architecture decision.

## Answer

**Start empty** (no Excel import). All fields tracked: candidate number/name/email, judge identity. The app is **fully admin-configurable**: rounds are editable (name + max score), and judges are assignable to specific rounds — so within the single pageant each of the 5 rounds can have its own judge pool, count, and reassignments. ('Different events → different judges' maps to per-round judge pools within the one event.)
