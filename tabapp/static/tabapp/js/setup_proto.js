/* PROTOTYPE — throwaway setup-workflow exploration (round 2).
   Behavior for variants A (wizard go-live check), B (bulk roster paste parser),
   C (round blueprint matrix), D (fairness audit filter). Loaded only when
   settings.SETUP_PROTOTYPE is on and ?variant=A|B|C|D is set. No network
   writes — all actions are read-only previews. */

(function () {
  "use strict";

  var toastTimer = null;
  function toast(msg) {
    var el = document.querySelector(".sp-toast");
    if (!el) {
      el = document.createElement("div");
      el.className = "sp-toast";
      el.setAttribute("role", "status");
      document.body.appendChild(el);
    }
    el.textContent = msg;
    el.classList.add("is-visible");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(function () { el.classList.remove("is-visible"); }, 3200);
  }

  function readJson(id) {
    var el = document.getElementById(id);
    if (!el) return null;
    try { return JSON.parse(el.textContent); } catch (e) { return null; }
  }

  function escHtml(value) {
    return String(value == null ? "" : value)
      .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
  }

  /* ── A · Guided Setup Wizard ───────────────────────────────────────── */
  function initA() {
    var btn = document.getElementById("sp-a-run");
    var out = document.getElementById("sp-a-result");
    var data = readJson("sp-a-data");
    if (!btn || !out || !data) return;
    btn.addEventListener("click", function () {
      var issues = [];
      (data.steps || []).forEach(function (s) {
        if (s.status === "warn" || s.status === "todo") issues.push(s.title + ": " + s.metric);
      });
      (data.checks || []).forEach(function (c) {
        if (c.status === "warn") issues.push(c.label);
      });
      out.hidden = false;
      if (!issues.length) {
        out.className = "sp-run-result is-ready";
        out.textContent = "Ready to open scoring — all " + (data.steps || []).length +
          " setup steps are complete and every pre-flight check is clear.";
      } else {
        out.className = "sp-run-result is-warn";
        out.textContent = "Review before opening scoring (" + issues.length + "): " +
          issues.slice(0, 3).join(" · ") + (issues.length > 3 ? " · …" : "");
      }
    });
  }

  /* ── B · Bulk Roster Parser ────────────────────────────────────────── */
  function initB() {
    var input = document.getElementById("sp-b-input");
    var tbody = document.getElementById("sp-b-preview-body");
    var formatSel = document.getElementById("sp-format");
    var data = readJson("sp-b-data");
    if (!input || !tbody || !formatSel || !data) return;
    var summaryValid = document.getElementById("sp-b-valid");
    var summaryErrors = document.getElementById("sp-b-errors");
    var summaryLines = document.getElementById("sp-b-lines");
    var statusPill = document.getElementById("sp-b-status");
    var importBtn = document.getElementById("sp-b-import");
    var importNote = document.getElementById("sp-b-import-note");

    var used = data.used || {};
    var usedNums = {};
    Object.keys(used).forEach(function (k) { usedNums[Number(k)] = used[k]; });

    function parseCsvLine(line) {
      var out = [], cur = "", inQ = false;
      for (var i = 0; i < line.length; i++) {
        var ch = line.charAt(i);
        if (inQ) {
          if (ch === '"') {
            if (line.charAt(i + 1) === '"') { cur += '"'; i++; }
            else inQ = false;
          } else cur += ch;
        } else if (ch === '"') inQ = true;
        else if (ch === ",") { out.push(cur); cur = ""; }
        else cur += ch;
      }
      out.push(cur);
      return out;
    }

    function parse() {
      var fmt = formatSel.value;
      var rawLines = input.value.split(/\r?\n/);
      var rows = [];
      var taken = Object.assign({}, usedNums);
      var autoNum = 1;
      function nextFree() {
        while (taken[autoNum]) autoNum++;
        return autoNum++;
      }

      var csvHasHeader = false;
      var csvHeaderIdx = -1;
      var csvCols = null;
      if (fmt === "csv") {
        for (var h = 0; h < rawLines.length; h++) {
          if (!rawLines[h].trim()) continue;
          var headerCells = parseCsvLine(rawLines[h]).map(function (c) { return c.trim().toLowerCase(); });
          if (headerCells.indexOf("name") !== -1 && headerCells.some(function (c) { return c === "number" || c === "no" || c === "#"; })) {
            csvHasHeader = true;
            csvHeaderIdx = h;
            var nIdx = headerCells.findIndex(function (c) { return c === "number" || c === "no" || c === "#"; });
            csvCols = { name: headerCells.indexOf("name"), number: nIdx };
          }
          break;
        }
      }

      rawLines.forEach(function (raw, idx) {
        var lineNo = idx + 1;
        if (!raw.trim()) return;
        if (fmt === "csv" && csvHasHeader && idx === csvHeaderIdx) return;
        var numberRaw = "", nameRaw = "";
        if (fmt === "names") {
          nameRaw = raw.trim();
        } else if (fmt === "csv") {
          var cells = parseCsvLine(raw).map(function (c) { return c.trim(); });
          if (csvCols) {
            numberRaw = cells[csvCols.number] || "";
            nameRaw = cells[csvCols.name] || "";
          } else if (cells.length >= 2) {
            numberRaw = cells[0];
            nameRaw = cells.slice(1).join(", ");
          } else {
            nameRaw = cells[0] || "";
          }
        } else {
          var m = raw.trim().match(/^(\d+)\s*(?:[,;\t]|[-–—]|\s+)\s*(.*)$/);
          if (m) { numberRaw = m[1]; nameRaw = m[2].trim(); }
          else {
            // Try a leading number with no name at all (e.g. "103").
            var onlyNum = raw.trim().match(/^(\d+)$/);
            if (onlyNum) { numberRaw = onlyNum[1]; nameRaw = ""; }
            else { nameRaw = raw.trim(); }
          }
        }

        var row = {
          line: lineNo, numberRaw: numberRaw, number: null, name: nameRaw,
          auto: false, status: "ok", message: "Ready to import"
        };

        if (!nameRaw) {
          row.status = "err";
          row.message = numberRaw ? "Name is missing" : "Missing number and name";
        } else if (fmt === "names" || (fmt === "csv" && !numberRaw && !/^\d+$/.test(numberRaw))) {
          if (fmt === "names" || csvCols === null) {
            row.auto = true;
            row.number = nextFree();
            taken[row.number] = row.name;
            row.message = "Auto-numbered #" + row.number;
          }
        }
        if (row.status !== "err" && !row.auto) {
          if (!numberRaw || !/^\d+$/.test(numberRaw)) {
            row.status = "err";
            row.message = numberRaw ? "Number must be a whole number" : "Number is missing";
          } else {
            var n = parseInt(numberRaw, 10);
            row.number = n;
            if (n < 1) {
              row.status = "err";
              row.message = "Number must be 1 or higher";
            } else if (usedNums[n] !== undefined) {
              row.status = "err";
              row.message = "Number " + n + " is already used by " + usedNums[n];
            } else {
              row.message = "Ready to import";
            }
          }
        }
        rows.push(row);
      });

      // Duplicate numbers inside the paste (only for rows that parsed a number).
      var byNum = {};
      rows.forEach(function (r) {
        if (r.number != null) {
          if (!byNum[r.number]) byNum[r.number] = [];
          byNum[r.number].push(r);
        }
      });
      Object.keys(byNum).forEach(function (k) {
        var group = byNum[k];
        if (group.length > 1) {
          group.forEach(function (r) {
            if (r.auto) return;
            r.status = "err";
            r.message = "Number " + k + " appears " + group.length + " times in this paste";
          });
        }
      });
      return rows;
    }

    var state = { rows: [], errors: 0, valid: 0 };

    function renderPreview() {
      var rows = state.rows;
      if (!rows.length) {
        tbody.innerHTML = '<tr><td colspan="4" class="sp-empty">Paste candidates on the left — rows appear here with duplicate and numbering checks.</td></tr>';
        statusPill.textContent = "Waiting for pasted rows";
        statusPill.className = "pill";
        importBtn.disabled = true;
        importNote.textContent = "Nothing is saved in this prototype — the button only demonstrates the flow.";
        return;
      }
      tbody.innerHTML = rows.map(function (r) {
        var cls = r.status === "err" ? "sp-row-err" : (r.auto ? "sp-row-warn" : "");
        var badgeCls = r.status === "err" ? "sp-badge-todo" : "sp-badge-done";
        var badgeText = r.status === "err" ? "Fix" : (r.auto ? "Auto" : "OK");
        var numDisplay = r.number != null ? r.number : (r.numberRaw ? escHtml(r.numberRaw) : "—");
        return '<tr class="' + cls + '">' +
          '<td class="muted">' + r.line + '</td>' +
          '<td><strong>' + numDisplay + '</strong></td>' +
          '<td>' + (r.name ? escHtml(r.name) : '<span class="sp-text-bad">missing</span>') + '</td>' +
          '<td><span class="sp-badge ' + badgeCls + '">' + badgeText + '</span> ' + escHtml(r.message) + '</td>' +
          '</tr>';
      }).join("");

      var valid = rows.filter(function (r) { return r.status === "ok"; }).length;
      var errors = rows.length - valid;
      summaryLines.textContent = rows.length;
      summaryValid.textContent = valid;
      summaryErrors.textContent = errors;
      if (errors) {
        statusPill.textContent = errors + " row" + (errors === 1 ? "" : "s") + " to fix";
        statusPill.className = "pill off";
      } else {
        statusPill.textContent = valid + " ready to import";
        statusPill.className = "pill on";
      }
      importBtn.disabled = errors > 0 || valid === 0;
      importBtn.textContent = valid ? "Import " + valid + " candidate" + (valid === 1 ? "" : "s") : "Import candidates";
      importNote.textContent = "Prototype preview only — " + valid +
        " candidate" + (valid === 1 ? "" : "s") + " would be created; nothing is saved here.";
    }

    function refresh() {
      state.rows = parse();
      renderPreview();
    }

    function fillExample() {
      var usedKeys = Object.keys(used).sort(function (a, b) { return Number(a) - Number(b); });
      var takenNum = usedKeys.length ? Number(usedKeys[0]) : null;
      var n1 = Number(data.next_number) || 1;
      var fmt = formatSel.value;
      var lines;
      if (fmt === "names") {
        lines = ["Maria Clara", "Ana Reyes", "Jose Rizal", "", "Gabriela Silang"];
      } else if (fmt === "csv") {
        lines = ["Number,Name", n1 + ",Maria Clara"];
        if (takenNum) lines.push(takenNum + ",Duplicate Of Existing");
        lines.push(n1 + ",Duplicate In Paste");
        lines.push((n1 + 1) + ",Ana Reyes");
        lines.push((n1 + 2) + ",Jose Rizal");
        lines.push(String(n1 + 3));
      } else {
        lines = [n1 + ", Maria Clara", (n1 + 1) + ", Ana Reyes"];
        if (takenNum !== null && takenNum !== n1 && takenNum !== n1 + 1) {
          lines.push(takenNum + ", Conflicts With Existing");
        }
        lines.push(n1 + ", Duplicate Number");
        lines.push((n1 + 2) + ", Jose Rizal");
        lines.push(String(n1 + 3));
      }
      input.value = lines.join("\n");
      refresh();
    }

    input.addEventListener("input", refresh);
    formatSel.addEventListener("change", fillExample);
    document.getElementById("sp-b-example").addEventListener("click", fillExample);
    document.getElementById("sp-b-clear").addEventListener("click", function () {
      input.value = "";
      refresh();
      input.focus();
    });
    importBtn.addEventListener("click", function () {
      var valid = state.rows.filter(function (r) { return r.status === "ok"; }).length;
      if (!valid || state.rows.some(function (r) { return r.status === "err"; })) {
        toast("Fix validation errors first.");
        return;
      }
      toast("Prototype preview only — " + valid + " candidate" + (valid === 1 ? "" : "s") + " would be imported. Nothing was saved.");
    });

    fillExample();
  }

  /* ── C · Round Blueprint Matrix ────────────────────────────────────── */
  function initC() {
    var body = document.getElementById("sp-c-body");
    var data = readJson("sp-c-data");
    if (!body || !data) return;
    var judges = data.judges || [];
    var activeCount = Number(data.active_count) || 0;
    var brand = data.brand || {};
    var countPill = document.getElementById("sp-c-count");
    var totalMaxEl = document.getElementById("sp-c-total-max");
    var entryCountEl = document.getElementById("sp-c-entry-count");
    var workloadNote = document.getElementById("sp-c-workload-note");
    var weightsEl = document.getElementById("sp-c-weights");
    var checksEl = document.getElementById("sp-c-checks");

    function cloneRows(list) {
      return (list || []).map(function (r, i) {
        return {
          name: r.name || "",
          min: r.min != null ? Number(r.min) : 0,
          max: r.max != null ? Number(r.max) : 10,
          order: r.order != null ? Number(r.order) : i + 1,
          stage: Number(r.stage) === 2 ? 2 : 1,
          judges: Array.isArray(r.judges) ? r.judges.slice() : []
        };
      });
    }

    var original = cloneRows(data.rounds);
    var rows = cloneRows(data.rounds);

    var PRESETS = {
      pageant5: [
        { name: "Opening Number", min: 0, max: 10, order: 1, stage: 1, judges: [] },
        { name: "Casual Wear", min: 0, max: 20, order: 2, stage: 1, judges: [] },
        { name: "Swimsuit", min: 0, max: 25, order: 3, stage: 1, judges: [] },
        { name: "Evening Gown", min: 0, max: 25, order: 4, stage: 1, judges: [] },
        { name: "Final Q&A", min: 0, max: 10, order: 5, stage: 1, judges: [] }
      ],
      twoStage: [
        { name: "Talent", min: 0, max: 30, order: 1, stage: 1, judges: [] },
        { name: "Casual Wear", min: 0, max: 20, order: 2, stage: 1, judges: [] },
        { name: "Evening Gown", min: 0, max: 25, order: 3, stage: 1, judges: [] },
        { name: "Final Interview", min: 0, max: 25, order: 4, stage: 2, judges: [] }
      ],
      talent: [
        { name: "Audition", min: 0, max: 20, order: 1, stage: 1, judges: [] },
        { name: "Showcase Performance", min: 0, max: 50, order: 2, stage: 1, judges: [] },
        { name: "Interview", min: 0, max: 10, order: 3, stage: 1, judges: [] }
      ]
    };

    function judgesText(ids) {
      if (!ids || !ids.length) return "All judges";
      var names = ids.map(function (id) {
        var j = judges.find(function (x) { return x.id === id; });
        return j ? j.name : ("Judge #" + id);
      });
      return names.join(", ");
    }

    function renderRows() {
      if (!rows.length) {
        body.innerHTML = '<tr><td colspan="7" class="sp-empty">No rounds in this blueprint yet — apply a template or add a round.</td></tr>';
      } else {
        body.innerHTML = rows.map(function (r, i) {
          return '<tr data-idx="' + i + '">' +
            '<td><input type="number" class="sp-col-order" data-field="order" min="0" value="' + escHtml(r.order) + '" aria-label="Order for round ' + (i + 1) + '"></td>' +
            '<td><input type="text" class="sp-name-input" data-field="name" value="' + escHtml(r.name) + '" placeholder="Round name" aria-label="Name for round ' + (i + 1) + '"></td>' +
            '<td><input type="number" class="sp-col-min" data-field="min" min="0" value="' + escHtml(r.min) + '" aria-label="Minimum score for round ' + (i + 1) + '"></td>' +
            '<td><input type="number" class="sp-col-max" data-field="max" min="0" value="' + escHtml(r.max) + '" aria-label="Maximum score for round ' + (i + 1) + '"></td>' +
            '<td><select class="sp-stage-select" data-field="stage" aria-label="Stage for round ' + (i + 1) + '">' +
              '<option value="1"' + (r.stage === 1 ? " selected" : "") + '>Prelims</option>' +
              '<option value="2"' + (r.stage === 2 ? " selected" : "") + '>Finals</option>' +
            '</select></td>' +
            '<td class="sp-judges-cell">' + escHtml(judgesText(r.judges)) + '</td>' +
            '<td><button type="button" class="sp-row-remove" data-remove="' + i + '" aria-label="Remove round ' + (i + 1) + '">&times;</button></td>' +
          '</tr>';
        }).join("");
      }
      refreshSidebar();
    }

    function refreshSidebar() {
      var totalMax = 0;
      var expectedEntries = 0;
      rows.forEach(function (r) {
        if (r.max > 0) totalMax += r.max;
        var panel = r.judges && r.judges.length ? r.judges.length : judges.length;
        expectedEntries += activeCount * panel;
      });
      if (countPill) countPill.textContent = rows.length + " round" + (rows.length === 1 ? "" : "s");
      if (totalMaxEl) totalMaxEl.textContent = totalMax;
      if (entryCountEl) entryCountEl.textContent = expectedEntries.toLocaleString();
      if (workloadNote) {
        workloadNote.textContent = activeCount
          ? "With " + activeCount + " active candidate" + (activeCount === 1 ? "" : "s") + " and " +
            (judges.length || "no") + " scoring judge" + (judges.length === 1 ? "" : "s") +
            ", this blueprint needs " + expectedEntries.toLocaleString() + " judge entr" +
            (expectedEntries === 1 ? "y" : "ies") + "."
          : "Add active candidates to calculate judge entry workload.";
      }
      if (weightsEl) {
        var valid = rows.filter(function (r) { return r.max > 0; });
        if (!valid.length || !totalMax) {
          weightsEl.innerHTML = '<p class="muted sp-preview-note">No positive max scores yet.</p>';
        } else {
          weightsEl.innerHTML = valid.map(function (r) {
            var share = (r.max / totalMax) * 100;
            return '<div class="sp-weight-row">' +
              '<div class="sp-weight-head"><strong>' + escHtml(r.name || "Unnamed round") + '</strong>' +
              '<span>' + r.max + ' pts · ' + share.toFixed(0) + '%</span></div>' +
              '<div class="sp-progress-track"><span style="width:' + share.toFixed(1) + '%;"></span></div>' +
              '</div>';
          }).join("");
        }
      }
      renderChecks(totalMax);
    }

    var lastChecks = [];
    function renderChecks(totalMax) {
      var checks = [];
      function add(status, label, detail) { checks.push({ status: status, label: label, detail: detail }); }

      if (!rows.length) {
        add("warn", "Blueprint is empty", "Apply a template or add at least one round.");
      }
      var unnamed = rows.filter(function (r) { return !String(r.name || "").trim(); });
      if (rows.length && unnamed.length) {
        add("warn", "Round names missing", unnamed.length + " row" + (unnamed.length === 1 ? "" : "s") + " need a name before saving.");
      }
      var badRange = rows.filter(function (r) {
        return !(Number(r.max) > 0) || Number(r.min) < 0 || Number(r.min) > Number(r.max);
      });
      if (badRange.length) {
        add("warn", "Score range needs fixing",
          (badRange[0].name || "Unnamed round") + ": min must be ≤ max and max must be above 0.");
      } else if (rows.length) {
        add("ok", "Score ranges are valid", "Every round has min ≤ max and max above 0.");
      }

      var orderSeen = {}, dupOrders = {};
      rows.forEach(function (r) {
        var o = Number(r.order);
        if (orderSeen[o]) dupOrders[o] = true;
        orderSeen[o] = true;
      });
      var dupList = Object.keys(dupOrders);
      if (dupList.length) {
        add("warn", "Duplicate order numbers", "Order " + dupList.join(", ") + " appears more than once, so row order is ambiguous.");
      }

      if (rows.length) {
        var maxes = rows.map(function (r) { return Number(r.max); }).filter(function (n) { return n > 0; });
        if (maxes.length) {
          var lo = Math.min.apply(null, maxes), hi = Math.max.apply(null, maxes);
          if (lo !== hi) {
            var hiRow = rows.find(function (r) { return Number(r.max) === hi; });
            var loRow = rows.find(function (r) { return Number(r.max) === lo; });
            add("warn", "Unequal round weights",
              (hiRow.name || "Unnamed") + " (" + hi + ") is worth " + (hi / lo).toFixed(1) + "× " +
              (loRow.name || "Unnamed") + " (" + lo + ") in the grand total because averages are added raw.");
          } else {
            add("ok", "Equal round weights", "Every round has max " + lo + ", so each round contributes the same ceiling.");
          }
        }
      }

      var hasStage1 = rows.some(function (r) { return Number(r.stage) === 1; });
      var hasStage2 = rows.some(function (r) { return Number(r.stage) === 2; });
      if (brand.two_stage) {
        if (!hasStage1 || !hasStage2) {
          add("warn", "Two-stage mode is ON but a stage is missing",
            (!hasStage1 ? "Add a Stage 1 (Prelims) round. " : "") +
            (!hasStage2 ? "Add a Stage 2 (Finals) round." : ""));
        } else {
          add("ok", "Two-stage blueprint fits the event",
            "Top " + brand.finalist_count + " advance; " + brand.carryover + "% of Stage 1 total carries into finals.");
        }
      } else if (hasStage2) {
        add("warn", "Finals rounds while two-stage mode is OFF",
          "Stage 2 rounds still count on the single-stage board. Enable two-stage mode in Event Settings or switch these rows to Prelims.");
      } else if (rows.length) {
        add("ok", "Single-stage blueprint", "Every round counts on one board; ties break by candidate number.");
      }

      if (!judges.length) {
        add("warn", "No scoring judges configured yet", "Add judges before opening scoring.");
      } else {
        var subsetCount = rows.filter(function (r) { return r.judges && r.judges.length; }).length;
        if (subsetCount) {
          add("info", "Some rounds use a judge subset",
            subsetCount + " round" + (subsetCount === 1 ? "" : "s") + " restrict which judges can score. Check the progress matrix before go-live.");
        } else {
          add("ok", "Every round uses the full panel", "All " + judges.length + " scoring judge" + (judges.length === 1 ? "" : "s") + " can score every round.");
        }
      }

      lastChecks = checks;
      checksEl.innerHTML = checks.map(function (c) {
        return '<li class="sp-check sp-check-' + c.status + '">' +
          '<span class="sp-check-dot" aria-hidden="true"></span>' +
          '<div class="sp-check-body"><strong>' + escHtml(c.label) + '</strong>' +
          '<p>' + escHtml(c.detail) + '</p></div></li>';
      }).join("");
    }

    body.addEventListener("input", function (ev) {
      var field = ev.target && ev.target.getAttribute("data-field");
      if (!field) return;
      var tr = ev.target.closest("tr[data-idx]");
      if (!tr) return;
      var idx = Number(tr.getAttribute("data-idx"));
      var r = rows[idx];
      if (!r) return;
      if (field === "name") r.name = ev.target.value;
      else if (field === "min" || field === "max" || field === "order" || field === "stage") {
        r[field] = ev.target.value === "" ? 0 : Number(ev.target.value);
      }
      refreshSidebar();
    });
    body.addEventListener("change", function (ev) {
      if (ev.target && ev.target.getAttribute("data-field") === "stage") {
        var tr = ev.target.closest("tr[data-idx]");
        if (tr) {
          var r = rows[Number(tr.getAttribute("data-idx"))];
          if (r) { r.stage = Number(ev.target.value); refreshSidebar(); }
        }
      }
    });
    body.addEventListener("click", function (ev) {
      var btn = ev.target.closest("[data-remove]");
      if (!btn) return;
      var idx = Number(btn.getAttribute("data-remove"));
      rows.splice(idx, 1);
      renderRows();
    });

    document.getElementById("sp-c-add").addEventListener("click", function () {
      var nextOrder = rows.reduce(function (m, r) { return Math.max(m, Number(r.order) || 0); }, 0) + 1;
      rows.push({ name: "", min: 0, max: 10, order: nextOrder, stage: 1, judges: [] });
      renderRows();
      var nameInputs = body.querySelectorAll(".sp-name-input");
      if (nameInputs.length) nameInputs[nameInputs.length - 1].focus();
    });

    var presetBtns = document.querySelectorAll(".sp-template-btn");
    presetBtns.forEach(function (btn) {
      btn.addEventListener("click", function () {
        var key = btn.getAttribute("data-preset");
        if (key === "custom") {
          rows = cloneRows(original);
          toast("Restored the event’s current rounds.");
        } else {
          rows = cloneRows(PRESETS[key] || []);
          toast("Template loaded into the matrix — nothing saved yet.");
        }
        renderRows();
      });
    });

    document.getElementById("sp-c-validate").addEventListener("click", function () {
      var warns = lastChecks.filter(function (c) { return c.status === "warn"; }).length;
      toast(warns ? "Blueprint needs review: " + warns + " guardrail" + (warns === 1 ? "" : "s") + " flagged."
                  : "Blueprint valid — every fairness guardrail passes.");
    });
    document.getElementById("sp-c-save").addEventListener("click", function () {
      if (!rows.length) { toast("Add at least one round before saving."); return; }
      var warns = lastChecks.filter(function (c) { return c.status === "warn"; }).length;
      if (warns) { toast("Fix the flagged guardrails first — nothing was saved (prototype)."); return; }
      toast("Prototype preview only — " + rows.length + " round" + (rows.length === 1 ? "" : "s") + " would be saved. Nothing was changed.");
    });

    renderRows();
  }

  /* ── D · Fairness Audit ────────────────────────────────────────────── */
  function initD() {
    var list = document.getElementById("sp-d-checks");
    var empty = document.getElementById("sp-d-empty-filter");
    if (!list) return;
    var buttons = document.querySelectorAll(".sp-filter-btn");
    var items = Array.prototype.slice.call(list.querySelectorAll(".sp-check"));
    buttons.forEach(function (btn) {
      btn.addEventListener("click", function () {
        buttons.forEach(function (b) { b.classList.remove("active"); });
        btn.classList.add("active");
        var filter = btn.getAttribute("data-filter");
        var shown = 0;
        items.forEach(function (item) {
          var match = filter === "all" || item.getAttribute("data-status") === "warn";
          item.hidden = !match;
          if (match) shown++;
        });
        if (empty) empty.hidden = shown > 0;
      });
    });
  }

  initA();
  initB();
  initC();
  initD();
})();
