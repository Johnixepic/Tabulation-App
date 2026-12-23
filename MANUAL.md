# Pageant Tabulation: User Manual

For event staff (admins and judges). No technical background needed.
For server operations, see `RUNBOOK.md`.

---

## 1. Getting started

1. Connect your phone/laptop to the **same network** as the event server (the LAN; no internet needed).
2. Open `http://<SERVER-IP>:2105/` in any browser. Not sure of the server address? The operator can
   point you to `http://<SERVER-IP>:2105/connect/`, which shows the login link big, with a
   **Copy address** button and plain steps.
3. Log in with the account you were given:
   - **Admins** land on the live **Scoreboard**.
   - **Judges** land on **Score Entry**.
4. "Welcome, `<your name>`" appears in the top-left corner; **Log out** sits at the top right.

> No account ships with a published password: setup creates the `admin` login with a random
> password printed once at first run, and judge accounts get their initial password from whoever
> created them. Change every password before show day — admins via My Settings (or Django admin →
> Users), judges via **Judges** → Reset on the admin side.

> **No Python on the server machine?** Windows releases include a ready-to-run binary: unzip
> `TabulationApp-<VERSION>-windows-x64.zip` and double-click `TabulationApp.exe`. Its first run
> prints the admin password in the console window: write it down, then change it at `/admin/`.

## 2. Judges: entering scores

1. Open **Score Entry** and pick a round. Finalized (locked) rounds are not offered. If the admin
   wrote a **description** for the round, it appears on both the card and the round page; read it
   before scoring.
2. Enter a score for every candidate. The round's **score range** (min–max) is shown on the round
   page and in the column header; scores outside it are rejected.
3. Tap **Submit**. You get a confirmation; your entries are kept, so you can leave and come back
   without losing anything.
4. Re-submitting a candidate simply **overwrites** your earlier score; there is no duplicate.
5. Every change is written to an audit trail (who changed what, when).

## 3. Admins: running the event

| Task | Where |
|------|-------|
| Overview of judges / rounds / candidates | Dashboard (`/manage/dashboard/`) |
| Add, edit, describe (judge guidance), set the **score range** (min/max) and **Stage** (Prelims/Finals), or **finalize** scoring rounds; order is suggested automatically | Rounds (`/manage/rounds/`) |
| Manage the candidate roster (numbers must be unique; the next free number is suggested for you) | Candidates (`/manage/candidates/`) |
| Manage judge accounts and identities, and add **extra admin operators** | Judges (`/manage/judges/`) |
| See which judges have scored which rounds (coverage matrix) | Progress (`/manage/progress/`) |
| Audit trail of every score entry/edit, newest first | Activity (`/manage/activity/`) |
| **Event Name**, slogan, logo, **color themes** (create/edit/apply event palettes), board background, **two-stage toggle**, **finalist count** and **carryover %**; change the Event Name for each new event | Event Settings (`/manage/settings/`) |
| Make the live board visible to anonymous devices (auditorium screens) | Event Settings → board visibility toggle |
| Download all scores as CSV | Export (`/export/`) |
| Wipe all entered scores (destructive: double confirmation) | Reset (`/reset/scores/`) |
| Print or screen the winners announcement | Final Results (`/results/`) |

### Creating a judge account
On the **Judges** page, **+ Add Judge** asks for Name, Email, **Login Username**, **Role**, and
Password. The username is what the judge types at `/login/`; leave it blank to use their email
instead. A password is required (an account without one can never log in). When editing, the current
username is pre-filled; changing the Email does **not** change the login username anymore.

### Adding more admins
The app is not limited to one admin. On the **Judges** page, **+ Add Judge**, set **Role** to
*Admin — full staff control*: that account lands on the Scoreboard after login and gets every staff
page (Dashboard, Rounds, Candidates, Progress, Activity, Event Settings, Export, Reset). There can be
as many admins as you need — useful as backups if one operator is busy or forgets a password. Two
guards keep you locked out of nothing: an account **cannot change its own role** and **cannot delete
its own row**; the original `admin` superuser is never listed here (recover it via the server console,
not this page). Admins can still reset each other's passwords with the **Reset** button below.

### A judge forgot their password
Click **Reset** on that judge's row. The old password can't be shown (it's stored hashed), so
this sets a new one: type it, or leave the field blank and a readable password is generated and
shown **once** in the green message — write it down and hand it to the judge. It stops working for
everyone else the moment you submit; ask the judge to change it in **My Settings** after logging in.

### Event colors (theme manager)
Event Settings carries a list of color themes — four presets are seeded (*Guild*, *Midnight*,
*Emerald*, *Royal*), and you can create, edit, and delete your own. Each theme is six swatches
(primary, accent, background, surface, surface-2, text); click a swatch to pick its color.
**Apply** copies a theme onto the event: anonymous auditorium screens and everyone whose personal
theme is *Guild* immediately see the new colors. Applying is a copy, not a link — deleting or
editing the theme afterwards never changes what's already applied.

### Live scoreboard
The **Scoreboard** updates the instant any judge submits (WebSocket, with an automatic polling
fallback if a network blocks it). The top scorer of each round column, and of the grand total, is
marked with an accent ring; ties are highlighted on every tied candidate. Columns nobody has scored
yet stay plain, so a fresh board never looks fully lit. On desktop the nav rail stays
pinned on the left while you scroll long pages — hover or focus it to expand the event name and
labels (on phones and tablets every destination sits in the bottom dock, with the full list under
the menu button in the top strip).

### Two-stage competition (Prelims → Finals)
Two-stage mode is **off by default**: most events run a single stage, where every round is on one
board and every candidate is scorable in every round. To use Prelims → Finals:

0. **Enable the mode.** Event Settings → tick **Two-stage competition (Prelims → Finals)** and save.
   Until then there are no tabs, no Advance Finalists button, and no cast restrictions anywhere.

Rounds belong to a **Stage**: Stage 1 = Prelims, Stage 2 = Finals (set per round on the Rounds page).

1. **Run Stage 1** as usual: every candidate is scorable in Prelims rounds and `/board/` shows
   the full-field board with best-per-category highlights.
2. **Announce the cast.** When prelim scoring is done, open `/board/` (Stage 1 tab) and click
   **Advance Finalists**. The top N candidates by prelim total become finalists; N is the
   **Finalist count** in Event Settings (default 3). They get a crown badge on the board.
   You can re-run it as many times as you like *until* any Stage 2 score exists; after that the
   cast is frozen.
3. **Run Stage 2.** Finals rounds only appear for the announced finalists: judges see them on the
   cast-only candidate list, and any attempt to score a non-finalist in a finals round is rejected
   server-side. The **Finalists** board (`/board/?mode=final`, or the tab on `/board/`) ranks the
   cast with medals and a **Stage 1 carry** column.
4. **Carryover (optional).** Set **Carryover %** in Event Settings (default 0) to fold that
   percentage of each finalist's Stage 1 total into their finals ranking. Example: 10% carryover,
   prelim total 90 → +9 carried into the finals total.
5. **Announce the winner.** Once a cast exists, `/results/` switches to the *Final Results: Stage 2*
   sheet (finalists only, carryover column included) and prints with the same logo header.

Resetting scores (the **Reset All Scores** button under Event Settings → Data, or
`reset_scores --yes`) wipes the finalist cast along with the scores.

### Announcing results
Open **Final Results** (`/results/`) for the top-3 podium and the full ranked table. Use the
**Print** button to produce the paper sheet; print styling strips navigation and the masthead so
only the results print, headed by the **Programmers Guild** and **Cristal e-College** logos and the
current **Event Name** (set under Event Settings). The page follows the same visibility rule as the
live board: staff always, anonymous viewers once the board is marked public in Event Settings;
judge accounts are blocked either way.

> The two logo images are copyrighted (used with school/club permission). They live outside version
> control in `media/brand/print/` and are gitignored on purpose; to swap them, replace those two
> files; no code change needed.

### Finalizing a round
When every judge has scored, open **Rounds** and click **Lock**. The round locks: no further
scores can be entered for it. Locked rounds show an **Unlock** button instead; unlocking asks
for confirmation first, so use it only if the lock was a mistake (judges can then score again).

### Scoring rules (how ranks are computed)
- Each round's score = the **mean of all judge inputs** for a candidate.
- A candidate's grand total = the **sum of that stage's round averages**: Prelims board totals all
  Stage 1 rounds; the Finalists board sums Stage 2 rounds plus the configured carryover from Stage 1.
- Ranking is by grand total, descending; ties break by candidate number (lower wins).
- Rounds can carry a **minimum score** (default 0 = off): judges physically cannot enter a value
  below it; it is an input floor only and never changes the ranking math.
- The board updates live over WebSockets the moment any score is submitted.

## 4. Personal settings (every account)

Open **My Settings** in the left rail (or from the bottom dock / All pages sheet on phones and tablets):

- **Theme**: 18 curated looks — nine light/dark families, one of which is your default *Programmers
  Guild* (tinted canvas, white cards, black structure, orange accent): *Midnight* (its dark sibling),
  *Sapphire*/*Sapphire Night*, *Emerald*/*Emerald Night*, *Ruby*/*Ruby Night*, *Royal*/*Royal Night*,
  *Gold*/*Gold Night*, *Rose*/*Rose Night*, *Teal*/*Teal Night*, *Monochrome*/*Monochrome Night*.
  Your choice follows your account on every device. Or flip instantly with the Dark/Light toggle
  button at the top right of any page: it swaps to your theme's dark twin (same colors, night canvas)
  and back again — your hue survives the switch.
- **Text Size**: *Normal* or *Large* for reading from a distance in bright venues.
- **Password** (staff accounts only): change the password for your own account; enter your current
  password, then the new one twice. Minimum 6 characters; common passwords (`admin123`, `password`…)
  and all-number ones are rejected by the built-in checks. Judge accounts have no self-service card:
  a judge's password is changed only by an admin (**Judges** → Reset, or Django admin → Users).
  Other devices stay logged in until they log out; only the *next* login uses the new password.

The admin's event colors (Event Settings → theme manager **Apply**) color the default theme; your
personal theme choice overrides it per user. Changes take effect immediately after saving.

## 5. Troubleshooting (event day)

| Symptom | Fix |
|---------|-----|
| Page won't load on a device | Check it's on the same Wi-Fi/LAN (guest WiFi and mobile data don't count); use `http://` not `https://`; ask the operator to confirm the server is up and the firewall is open; Windows: run `TabulationApp.bat status` on the server (re-running `TabulationApp.bat` opens the port), Linux: `bash scripts/firewall.sh status` (`RUNBOOK.md` §Event Night). |
| Login rejected | Confirm caps lock and exact username/password. Test accounts are case-sensitive lowercase. |
| Score didn't appear on the board | Check the judge is assigned to that round (Judges page); refresh the board; it auto-updates over WebSocket but a manual reload clears odd states. |
| Round won't accept scores | The round may be finalized, or your account isn't assigned to it. Ask an admin to check Rounds/Judges. |
| Duplicate-number error when adding a candidate | Candidate numbers are unique; pick an unused number (see the roster). |
| Submitting says "some scores failed: no judge profile is linked to this account" | The login account has no Judge record behind it. An admin links them on the Judges page (Edit → username), or the account's email must match an unlinked Judge record so scoring self-heals on first submit. |

## 6. Quick reference: URLs

| Page | URL | Who |
|------|-----|-----|
| Connection help (share with judges) | `/connect/` | everyone: shows the login link + copy button |
| Login | `/login/` | everyone |
| Score Entry | `/score/home/` | judges |
| Round scoring | `/score/round/<id>/` | judges (assigned) |
| Live board | `/board/` | staff (public if enabled) |
| Finalists board | `/board/?mode=final` | staff (public if enabled) |
| Dashboard | `/manage/dashboard/` | admins |
| Judge progress | `/manage/progress/` | admins |
| Score activity | `/manage/activity/` | admins |
| Final results | `/results/` | staff (public if board is) |
| My Settings | `/settings/` | all logged-in users |

