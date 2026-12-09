Type: grilling
Status: resolved
Frontier: yes

## Question

How do judges **authenticate and submit scores** over the LAN? Two main options:

- (a) **Score-only link/token**: a shareable URL per judge (or per round); no login; fastest on mobile. Trade-off: weaker accountability for who scored.
- (b) **Per-judge login account**: email/password or a sign-in code; strong accountability, tracks which judge entered what.

Which does this pageant need, and are there hybrid needs (e.g. staff login + guest score links)?

## Answer

**Hybrid auth.** Two roles: `admin` (the user, full control) and `judge` (guest access). Each judge is a **unique, named identity**, so scores are attributable per-judge and any mistake can be traced back to the exact judge. This means per-judge login accounts (with unique email/login), not anonymous score-only links.
