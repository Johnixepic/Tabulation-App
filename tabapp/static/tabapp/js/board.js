/* Live board client. The WebSocket feed pushes fresh leaderboards on every
   score submission; a slow HTTP poll runs underneath in BOTH modes as a
   freshness backstop, so the board self-heals even when the socket dies
   silently (half-open connection, black-holed Wi-Fi) — the failure mode no
   event hook catches. The status chip is honest about it: green "live" on any
   successful render (WS frame or poll), amber "stale — retrying" once
   consecutive fetch failures pile up, auto-recovering on the next success. */
(function () {
  const proto = location.protocol === "https:" ? "wss" : "ws";
  const url = proto + "://" + location.host + "/ws/board/";
  const boardEl = document.getElementById("board");
  const liveEl = document.getElementById("live");

  // Two boards share this script. The Stage 1 board rides the WebSocket for
  // sub-second latency during score bursts; the Finalists board (mode=final)
  // changes rarely and polls only.
  const modeEl = document.querySelector("[data-board-mode]");
  const MODE = modeEl ? modeEl.dataset.boardMode : "prelim";
  const isFinal = MODE === "final";

  const STALE_AFTER = 3;                    // consecutive failures → amber chip
  // Finals: the poll IS the feed. Prelims: a slow truth/health signal under
  // the WS push (cheap on LAN — one small query per board).
  const POLL_MS = isFinal ? 2500 : 10000;

  let ws;
  let reconnectMs = 500;
  let wsOpen = false;
  let wsConnecting = false;   // guards against parallel sockets on rapid close/open churn
  let pollTimer = null;
  let failStreak = 0;         // consecutive snapshot failures (drives the chip)
  let degraded = false;       // chip already amber → transition-only console logging
  let badFrameWarned = false; // same idea for malformed WS frames

  function setStatus(state) {
    if (!liveEl) return;
    if (state === "live") liveEl.innerHTML = '<span class="live-dot on"></span> live';
    else if (state === "stale") liveEl.innerHTML = '<span class="live-dot warn"></span> stale — retrying';
    else liveEl.innerHTML = '<span class="live-dot"></span> waiting';
  }

  // Any fully successful render proves the feed is alive, whatever transport
  // delivered it. Resets the failure streak and restores the green chip.
  function noteSuccess() {
    failStreak = 0;
    badFrameWarned = false;
    if (degraded) {
      degraded = false;
      console.info("[board] feed recovered");
    }
    setStatus("live");
  }

  // Count one failed snapshot fetch. Intermediate failures are silent; the
  // chip goes amber only after STALE_AFTER in a row, with one warning per
  // degradation (transition-only logging — no spam during long outages).
  function noteFailure(err) {
    failStreak += 1;
    if (failStreak >= STALE_AFTER && !degraded) {
      degraded = true;
      console.warn("[board] " + failStreak + " consecutive snapshot failures — board may be stale", err);
      setStatus("stale");
    }
  }

  // Always-on freshness poll: runs in both modes from page load. Never stopped,
  // even while the WS is open — that is what makes a silently dead socket heal.
  function startPolling() {
    if (pollTimer) return;
    pollTimer = setInterval(fetchSnapshot, POLL_MS);
  }

  async function fetchSnapshot() {
    try {
      const qs = isFinal ? "?mode=final" : "";
      const resp = await fetch("/board/data/" + qs, { headers: { "Accept": "application/json" } });
      if (!resp.ok) { noteFailure(new Error("HTTP " + resp.status)); return; }
      render(await resp.json());
      noteSuccess();
    } catch (e) {
      // Counted, not swallowed: a server-down board looks nothing like an
      // idle one — after STALE_AFTER failures the chip says so out loud.
      noteFailure(e);
    }
  }

  // Escape untrusted text before it goes through innerHTML (candidate names
  // are admin-entered; the table is built as an HTML string).
  function esc(s) {
    return String(s ?? "").replace(/[&<>"']/g, (c) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
    }[c]));
  }

  function render(data) {
    if (!boardEl) return;
    
    // Handle empty state
    if (!data || !Array.isArray(data.leaderboard) || data.leaderboard.length === 0) {
      if (boardEl) {
        const msg = isFinal
          ? "No finalists yet. An admin must press “Advance Finalists” on the Stage 1 board."
          : "No scores yet. Waiting for judges to submit scores.";
        boardEl.innerHTML = '<tr><td colspan="100%" class="muted" style="text-align:center;padding:40px;">' + msg + "</td></tr>";
      }
      return;
    }
    
    boardEl.innerHTML = "";
    const frag = document.createDocumentFragment();
    data.leaderboard.forEach((row, i) => {
      const tr = document.createElement("tr");
      if (i === 0) tr.className = "leader";
      else if (row.rank <= 3) tr.className = "podium-" + row.rank;
      // Top-3 rank medal: Material military_tech (U+EA3F), tinted gold/silver/
      // bronze by place via the .m1/.m2/.m3 classes in style.css.
      const medal = row.rank <= 3 ? '<span class="icon medal m' + row.rank + '" aria-hidden="true">\uEA3F</span>' : "";
      let tds = '<td class="rank">' + medal + row.rank + '</td>';
      tds += '<td class="cand-num">#' + esc(row.number) + '</td>';
      // Stage 1 board badges the announced cast; the finals board is all finalists.
      const badge = (!isFinal && row.is_finalist) ? ' <span class="icon" title="Finalist" aria-label="Finalist">\uECB3</span>' : "";
      // Optional portrait (server-generated URL; esc() for the attribute anyway).
      const photo = row.photo ? '<img class="cand-photo" src="' + esc(row.photo) + '" alt="" loading="lazy">' : "";
      tds += '<td class="cand-name">' + photo + '<strong>' + esc(row.name) + '</strong>' + badge + '</td>';
      if (isFinal) {
        // Carryover column: the Stage 1 points folded into this finalist's total.
        const carry = Number(row.carryover || 0).toFixed(2);
        tds += '<td class="muted">' + carry + '</td>';
      }
      // Per-category highlight: the server flags the top scorer of each round
      // column (best_rounds) and of the grand total (best_total); ties are all
      // flagged. Columns nobody has scored stay plain.
      const rounds = row.rounds || [];
      for (let ri = 0; ri < rounds.length; ri++) {
        const best = row.best_rounds && row.best_rounds[ri] ? ' class="best"' : "";
        tds += '<td' + best + '>' + Number(rounds[ri].avg).toFixed(2) + '</td>';
      }
      const totBest = row.best_total ? ' class="best"' : "";
      tds += '<td' + totBest + '><strong>' + Number(row.grand_total).toFixed(2) + '</strong></td>';
      tr.innerHTML = tds;
      frag.appendChild(tr);
    });
    boardEl.appendChild(frag);
  }

  function scheduleReconnect() {
    setTimeout(connect, reconnectMs);
    reconnectMs = Math.min(reconnectMs * 2, 5000);
  }

  // Jump the backoff queue: used when the network/tab comes back and we know
  // a stale socket is likely (the board may have missed pushes while hidden).
  function fastRecover() {
    if (isFinal) { fetchSnapshot(); return; }   // finals board: polling only
    reconnectMs = 500;
    fetchSnapshot();
    if (ws && ws.readyState === WebSocket.OPEN) return;   // healthy; snapshot already refreshed
    if (!ws || ws.readyState === WebSocket.CLOSED) { connect(); return; }
    // Stale CONNECTING/CLOSING socket (hung half-open connection): drop it and
    // let onclose schedule a fresh one at the reset backoff. Closing a socket
    // that is already failing throws by design — silence here is intentional;
    // onclose does the real recovery work.
    try { ws.close(); } catch (e) {}
  }

  function connect() {
    if (wsOpen || wsConnecting) return;   // never stack parallel sockets
    wsConnecting = true;
    try {
      ws = new WebSocket(url);
    } catch (e) {
      // Constructor threw (bad URL/blocked): the always-on poll keeps the board
      // honest either way; just retry the socket at the backoff. Silence is
      // intentional — this path only means "WS transport unavailable".
      wsConnecting = false;
      scheduleReconnect();
      return;
    }
    // No connect-timeout fallback needed: the freshness poll already runs from
    // page load, so a hung socket degrades to polling by itself.
    ws.onopen = () => { reconnectMs = 500; wsOpen = true; wsConnecting = false; };
    ws.onmessage = (ev) => {
      try {
        render(JSON.parse(ev.data));
        noteSuccess();
      } catch (e) {
        // Malformed frame or render exception: keep the last good table on
        // screen — the next WS push or poll tick heals it. Warn once per bad
        // stretch, not per frame (transition-only logging).
        if (!badFrameWarned) {
          badFrameWarned = true;
          console.warn("[board] ignoring malformed WS frame; keeping last render", e);
        }
      }
    };
    ws.onclose = () => {
      wsOpen = false;
      wsConnecting = false;
      fetchSnapshot();   // refresh immediately; the poll keeps running regardless
      scheduleReconnect();
    };
    ws.onerror = () => {
      // Closing a failing socket throws by design; onclose does the real work.
      // Silence is intentional — every failure path is counted elsewhere.
      try { ws.close(); } catch (e) {}
    };
  }

  // Keep tablets awake while the board is on screen. Wake locks are released
  // when the tab hides, so re-request on every return to visibility. Refusals
  // (battery saver, no support, hidden tab) are common and harmless — silence
  // is intentional; the board works fine without the lock.
  function keepAwake() {
    try { if ("wakeLock" in navigator) navigator.wakeLock.request("screen"); } catch (e) {}
  }

  // Resilience: laptops/tablets sleep and Wi-Fi roams mid-event. When the tab
  // becomes visible again or the network returns, recover immediately instead
  // of waiting out the reconnect backoff or the next poll tick.
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) { fastRecover(); keepAwake(); }
  });
  window.addEventListener("online", fastRecover);

  startPolling();          // both modes: freshness backstop + finals feed
  if (!isFinal) connect(); // prelims add the WS push layer on top
  keepAwake();
})();