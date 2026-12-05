/* Live board WebSocket client. Receives leaderboard updates pushed by the server
   whenever a judge submits a score, and renders them into the table. */
(function () {
  const proto = location.protocol === "https:" ? "wss" : "ws";
  const url = proto + "://" + location.host + "/ws/board/";
  const boardEl = document.getElementById("board");
  const liveEl = document.getElementById("live");

  let ws;
  let reconnectMs = 500;
  let wsOpen = false;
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
      const resp = await fetch("/board/data/", { headers: { "Accept": "application/json" } });
      if (!resp.ok) return;
      render(await resp.json());
    } catch (e) {}
  }

  function render(data) {
    if (!boardEl) return;
    
    // Handle empty state
    if (!data || !Array.isArray(data.leaderboard) || data.leaderboard.length === 0) {
      if (boardEl) {
        boardEl.innerHTML = '<tr><td colspan="100%" class="muted" style="text-align:center;padding:40px;">No scores yet. Waiting for judges to submit scores.</td></tr>';
      }
      return;
    }
    
    boardEl.innerHTML = "";
    const frag = document.createDocumentFragment();
    const MEDALS = ["🥇", "🥈", "🥉"];
    data.leaderboard.forEach((row, i) => {
      const tr = document.createElement("tr");
      if (i === 0) tr.className = "leader";
      else if (row.rank <= 3) tr.className = "podium-" + row.rank;
      const medal = MEDALS[row.rank - 1] || "";
      let tds = '<td class="rank">' + medal + row.rank + '</td>';
      for (const rnd of row.rounds || []) {
        tds += '<td>' + Number(rnd.avg).toFixed(2) + '</td>';
      }
      tds += '<td><strong>' + Number(row.grand_total).toFixed(2) + '</strong></td>';
      tr.innerHTML = tds;
      frag.appendChild(tr);
    });
    boardEl.appendChild(frag);
  }

  function connect() {
    try {
      ws = new WebSocket(url);
    } catch (e) { startPolling(); return; }
    setStatus(false);
    // If the socket hasn't opened within 3s (hang, blocked port), fall back to polling.
    setTimeout(() => { if (!wsOpen && pollTimer === null) startPolling(); }, 3000);
    ws.onopen = () => { reconnectMs = 500; wsOpen = true; stopPolling(); setStatus("live"); };
    ws.onmessage = (ev) => {
      try { render(JSON.parse(ev.data)); } catch (e) {}
    };
    ws.onclose = () => {
      wsOpen = false;
      startPolling();
      setTimeout(connect, reconnectMs);
      reconnectMs = Math.min(reconnectMs * 2, 5000);
    };
    ws.onerror = () => { try { ws.close(); } catch (e) {} };
  }

  // Keep tablets awake while the board is on screen.
  function keepAwake() {
    try { if ("wakeLock" in navigator) navigator.wakeLock.request("screen"); } catch (e) {}
  }
  connect(); keepAwake();
})();
