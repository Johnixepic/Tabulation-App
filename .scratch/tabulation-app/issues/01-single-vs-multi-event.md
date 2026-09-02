Type: grilling
Status: resolved
Frontier: yes

## Question

Does the app support **one pageant at a time**, or **multiple concurrent/historical events** (e.g. past pageants + the current one)? If multi-event, how are candidates and rounds scoped per event — is each event its own isolated set of rounds/candidates, or shared candidates across events?

This decides whether `Event` is a first-class model with candidates/rounds cascading from it, or whether the app is single-context.

## Answer

**Single-event.** One active pageant at a time; on finalization it is archived and not reopened. No `Event` multi-tenant model — candidates, rounds, and scores are top-level entities. Resolved via grilling with the user.
