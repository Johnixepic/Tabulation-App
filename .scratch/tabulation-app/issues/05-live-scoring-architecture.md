Type: research
Status: resolved
Frontier: yes

## Question

What is the best **Django architecture for real-time live scoring** over a LAN server-to-judges network, given a local SQLite backend? Specifically:

- Data model for live scores (how to keep per-round averages and grand totals correct as judges submit concurrently).
- Real-time delivery of the leaderboard to any number of devices on the LAN: **WebSocket/Django Channels** vs **long-polling/SSE** — tradeoffs, complexity, and a recommended default for ~13–14 concurrent judges on one server.
- Any gotchas with SQLite under concurrent writes (and how to mitigate).

Capture findings as a file at `research/live-scoring-architecture.md` with a pointer back to this ticket.

## Answer

Resolved by research subagent (live-scoring-arch). Findings captured at `../research/live-scoring-architecture.md` with a context pointer back to this ticket.
