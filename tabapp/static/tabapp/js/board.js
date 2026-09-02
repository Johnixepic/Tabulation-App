/* Live board WebSocket client. Receives leaderboard updates pushed by the server
   whenever a judge submits a score, and renders them into the table. */
(function () {
  const proto = location.protocol === "https:" ? "wss" : "ws";
  const url = proto + "://" + location.host + "/ws/board/";
  const boardEl = document.getElementById("board");
  const liveEl = document.getElementById("live");

  let ws;
  let reconnectMs = 500;

  function setStatus(on) {
    if (!liveEl) return;
    liveEl.innerHTML = on ? '<span class="live-dot on"></span> live' : '<span class="live-dot"></span> waiting';
  }

  function render(data) {
    if (!boardEl || !data || !Array.isArray(data.leaderboard)) return;
    boardEl.innerHTML = "";
    const frag = document.createDocumentFragment();
    data.leaderboard.forEach((row, i) => {
      const tr = document.createElement("tr");
      if (i === 0) tr.className = "leader";
      let tds = '<td class="rank">' + row.rank + '</td>';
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
    } catch (e) { return; }
    setStatus(false);
    ws.onopen = () => { reconnectMs = 500; };
    ws.onmessage = (ev) => {
      try { render(JSON.parse(ev.data)); } catch (e) {}
    };
    ws.onclose = () => {
      setStatus(false);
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