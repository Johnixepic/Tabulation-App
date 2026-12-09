/* tablesort.js: click-to-sort for every data table in the app.

   Upgrades any <table> whose header row has two or more columns. Sorting is
   re-applied automatically when rows are replaced wholesale (the live board
   re-renders over WebSocket), so an active sort survives fresh data without
   loops: after each external mutation we compare row identity against the
   order we last produced and only re-sort when something actually changed.
   Empty cells and the "-" placeholder always sort last, in either direction.
   Columns that are fully numeric (including %, commas, currency prefixes)
   compare numerically; everything else compares as text with numeric-aware
   ordering ("9" before "10"). Keyboard: headers are focusable; Enter/Space
   toggles the sort. */
(function () {
  "use strict";

  var state = new WeakMap();            // table -> { col, dir, rows }
  var NUMERIC_RE = /^[+-]?[$€£]?\d[\d,]*(\.\d+)?%?$/;

  function cellText(td) {
    return (td.textContent || "").trim();
  }

  function isEmpty(text) {
    return text === "" || text === "-";
  }

  function numericValue(text) {
    var n = parseFloat(text.replace(/[$€£,\s%]/g, ""));
    return isNaN(n) ? null : n;
  }

  // A column is numeric when every non-empty data cell parses as a number.
  function columnIsNumeric(rows, col) {
    var seen = false;
    for (var i = 0; i < rows.length; i++) {
      var td = rows[i].cells[col];
      if (!td) continue;
      var text = cellText(td);
      if (isEmpty(text)) continue;
      if (!NUMERIC_RE.test(text)) return false;
      seen = true;
    }
    return seen;
  }

  function compareCells(a, b, col, numeric, dir) {
    var ta = cellText(a), tb = cellText(b);
    var ea = isEmpty(ta), eb = isEmpty(tb);
    if (ea || eb) {
      // Empties sort last in both directions; two empties are equal.
      if (ea && eb) return 0;
      return ea ? 1 : -1;
    }
    var r;
    if (numeric) {
      var na = numericValue(ta), nb = numericValue(tb);
      if (na === null || nb === null) r = ta.localeCompare(tb, undefined, { numeric: true });
      else r = na - nb;
    } else {
      r = ta.localeCompare(tb, undefined, { numeric: true, sensitivity: "base" });
    }
    return dir * r;
  }
  function headerCells(table) {
    return Array.prototype.slice.call(table.querySelectorAll("thead th"));
  }

  // Rows that match the header width; the board's single-cell empty-state
  // row (colspan) is excluded so it is never moved or compared as data.
  function dataRows(table) {
    var cols = headerCells(table).length;
    return Array.prototype.slice.call(table.querySelectorAll("tbody tr"))
      .filter(function (tr) { return tr.cells.length === cols; });
  }

  function applySort(table, col, dir) {
    var tbody = table.tBodies[0];
    if (!tbody) return;
    var rows = dataRows(table);
    var numeric = columnIsNumeric(rows, col);
    var sorted = rows.slice().sort(function (x, y) {
      return compareCells(x.cells[col], y.cells[col], col, numeric, dir);
    });
    // Re-append in order; already-correct rows land back where they were.
    sorted.forEach(function (tr) { tbody.appendChild(tr); });

    var s = state.get(table);
    if (!s) { s = {}; state.set(table, s); }
    s.col = col;
    s.dir = dir;
    // Record the FULL row list (including any empty-state row) so the observer
    // can tell "DOM matches my last order" from "rows were replaced".
    s.rows = Array.prototype.slice.call(tbody.querySelectorAll("tbody tr"));

    headerCells(table).forEach(function (th, i) {
      var arrow = th.querySelector(".sort-arrow");
      if (i === col) {
        th.setAttribute("aria-sort", dir > 0 ? "ascending" : "descending");
        if (!arrow) {
          arrow = document.createElement("span");
          arrow.className = "sort-arrow";
          arrow.setAttribute("aria-hidden", "true");
          th.appendChild(arrow);
        }
        arrow.textContent = dir > 0 ? "\u25B2" : "\u25BC";
      } else {
        th.removeAttribute("aria-sort");
        if (arrow) arrow.remove();
      }
    });
  }

  function toggleSort(table, col) {
    var s = state.get(table);
    // Same column: flip direction. Different column: start ascending.
    var dir = (s && s.col === col && s.dir > 0) ? -1 : 1;
    applySort(table, col, dir);
  }

  function onHeaderClick(e) {
    var th = e.currentTarget;
    var table = th.closest("table");
    if (!table) return;
    toggleSort(table, headerCells(table).indexOf(th));
  }

  function bindTable(table) {
    var ths = headerCells(table);
    if (ths.length < 2 || !table.tBodies || !table.tBodies.length) return;
    table.classList.add("sortable-table");

    ths.forEach(function (th) {
      th.setAttribute("tabindex", "0");
      th.addEventListener("click", onHeaderClick);
      th.addEventListener("keydown", function (e) {
        if (e.key === "Enter" || e.key === " " || e.key === "Spacebar") {
          e.preventDefault();
          toggleSort(table, headerCells(table).indexOf(th));
        }
      });
    });

    // Re-apply the active sort when rows are replaced wholesale (the board's
    // WebSocket re-render swaps every <tr>). Row-identity comparison breaks
    // the feedback loop: our own re-sort leaves the DOM matching s.rows, so
    // the next callback is a no-op.
    var observer = new MutationObserver(function () {
      var s = state.get(table);
      if (!s) return;
      var current = Array.prototype.slice.call(table.querySelectorAll("tbody tr"));
      var same = current.length === s.rows.length &&
        current.every(function (r, i) { return r === s.rows[i]; });
      if (same) return;
      applySort(table, s.col, s.dir);
    });
    observer.observe(table.tBodies[0], { childList: true });
  }

  function init() {
    document.querySelectorAll("table").forEach(bindTable);
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})();
