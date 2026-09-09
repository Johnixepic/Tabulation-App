# Ticket #11 — Production hardening (SECRET_KEY + DEBUG)

## Context
The app currently ships with a known placeholder `DJANGO_SECRET_KEY` and
`DEBUG=1` by default. These are fine for development but must be changed before
running on the LAN at an event.

## Acceptance criteria
- [ ] A real `DJANGO_SECRET_KEY` is generated and stored in `.env` on the server
- [ ] `DJANGO_DEBUG=0` is set in `.env` on the server
- [ ] The app starts without Django debug toolbar or verbose error pages
- [ ] `.env` is listed in `.gitignore` (verify it already is)

## Implementation notes
This is a **server-side setup task**, not a code change:
```powershell
# On the Windows server, generate a real key:
python -c "from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())"
# Copy the output into .env:
# DJANGO_SECRET_KEY=<32-char string>
# DJANGO_DEBUG=0
```
The `.env` file is already gitignored (check `.gitignore`).

## Files to touch
- `.env` (created/edited on server, never committed)
- Verify `.gitignore` contains `.env`
