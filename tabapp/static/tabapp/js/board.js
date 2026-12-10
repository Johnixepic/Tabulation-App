/* Live board WebSocket client. Receives leaderboard updates pushed by the server
   whenever a judge submits a score, and renders them into the table. */
(function () {
  const proto = location.protocol === "https:" ? "wss" : "ws";
  const url = proto + "://" + location.host + "/ws/board/";
  const boardEl = document.getElementById("board");
  const liveEl = document.getElementById("live");

  // Two boards share this script. The Stage 1 board rides the WebSocket feed;
  // the Finalists board (mode=final) polls instead, because the server only pushes
  // Stage 1 snapshots over WS, and finals data changes rarely.
  const modeEl = document.querySelector("[data-board-mode]");
  const MODE = modeEl ? modeEl.dataset.boardMode : "prelim";
  const isFinal = MODE === "final";

  let ws;
  let reconnectMs = 500;
  let wsOpen = false;
  let wsConnecting = false;   // guards against parallel sockets on rapid close/open churn
  let pollTimer = null;

  function setStatus(state) {
    if (!liveEl) return;
    if (state === "live") liveEl.innerHTML = '<span class="live-dot on"></span> live';
    else if (state === "polling") liveEl.innerHTML = '<span class="live-dot"></span> updating…';
    else liveEl.innerHTML = '<span class="live-dot"></span> waiting';
  }

  // Polling fallback: if WebSocket never connects (proxy/firewall trouble),
  // keep the board fresh by fetching snapshots over plain HTTP.
  function startPolling() {
    if (pollTimer) return;
    setStatus("polling");
    pollTimer = setInterval(fetchSnapshot, 2500);
  }

  function stopPolling() {
    if (pollTimer) { clearInterval(pollTimer); pollTimer = null; }
  }

  async function fetchSnapshot() {
    try {
      const qs = isFinal ? "?mode=final" : "";
      const resp = await fetch("/board/data/" + qs, { headers: { "Accept": "application/json" } });
      if (!resp.ok) return;
      render(await resp.json());
    } catch (e) {}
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
    // let onclose schedule a fresh one at the reset backoff.
    try { ws.close(); } catch (e) {}
  }

  function connect() {
    if (wsOpen || wsConnecting) return;   // never stack parallel sockets
    wsConnecting = true;
    try {
      ws = new WebSocket(url);
    } catch (e) { wsConnecting = false; startPolling(); scheduleReconnect(); return; }
    setStatus(false);
    // If the socket hasn't opened within 3s (hang, blocked port), fall back to polling.
    setTimeout(() => { if (!wsOpen && pollTimer === null) startPolling(); }, 3000);
    ws.onopen = () => { reconnectMs = 500; wsOpen = true; wsConnecting = false; stopPolling(); setStatus("live"); };
    ws.onmessage = (ev) => {
      try { render(JSON.parse(ev.data)); } catch (e) {}
    };
    ws.onclose = () => {
      wsOpen = false;
      wsConnecting = false;
      startPolling();
      scheduleReconnect();
    };
    ws.onerror = () => { try { ws.close(); } catch (e) {} };
  }

  // Keep tablets awake while the board is on screen. Wake locks are released
  // when the tab hides, so re-request on every return to visibility.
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

  if (isFinal) startPolling(); else connect();
  keepAwake();
})();