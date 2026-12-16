/* Local-first multi-symbol watchlists. No server-side private data. */
(function () {
  "use strict";
  var $ = function (id) { return document.getElementById(id); };
  var KEY = "bml_watchlists_v1";
  var state = {
    lists: [], activeId: null, quotes: {}, catalogue: null, catalogueById: null,
    selected: null, loading: false, timer: null, pendingImport: null, lastAsOf: null
  };

  function nowIso() { return new Date().toISOString(); }
  function slugId() { return BML.uid("wl"); }

  function starter() {
    var id = slugId();
    return {
      version: 1, activeId: id,
      lists: [{ id: id, name: "Indices", symbols: ["NIFTY", "BANKNIFTY", "SENSEX"],
                created_at: nowIso(), updated_at: nowIso() }]
    };
  }

  function validName(name) {
    return typeof name === "string" && name.trim().length >= 1 && name.trim().length <= 60;
  }
  function validSymbol(s) {
    return typeof s === "string" && /^[A-Z0-9][A-Z0-9&._-]{0,29}$/.test(s);
  }

  function normalize(raw) {
    if (!raw || !Array.isArray(raw.lists)) return null;
    var lists = [], ids = {}, names = {};
    raw.lists.slice(0, 30).forEach(function (l) {
      if (!l || !validName(l.name)) return;
      var name = String(l.name).trim();
      if (names[name.toLowerCase()]) return;
      names[name.toLowerCase()] = true;
      var id = (typeof l.id === "string" && /^[A-Za-z0-9_-]{1,80}$/.test(l.id) && !ids[l.id]) ? l.id : slugId();
      ids[id] = true;
      var syms = [];
      (Array.isArray(l.symbols) ? l.symbols : []).slice(0, 200).forEach(function (s) {
        s = String(s == null ? "" : s).toUpperCase().trim();
        if (validSymbol(s) && syms.indexOf(s) < 0) syms.push(s);
      });
      lists.push({
        id: id, name: name, symbols: syms,
        created_at: typeof l.created_at === "string" ? l.created_at : nowIso(),
        updated_at: typeof l.updated_at === "string" ? l.updated_at : nowIso()
      });
    });
    if (!lists.length) return null;
    return { lists: lists, activeId: lists.some(function (l) { return l.id === raw.activeId; }) ? raw.activeId : lists[0].id };
  }

  function save() {
    var ok = BML.writeJSON(KEY, {
      version: 1, activeId: state.activeId, lists: state.lists
    });
    if (!ok) banner("Storage write failed — this tab keeps the lists in memory, but they will disappear when it closes.", "bad");
    return ok;
  }

  function active() {
    return state.lists.filter(function (l) { return l.id === state.activeId; })[0] || state.lists[0] || null;
  }

  function touch(list) { if (list) list.updated_at = nowIso(); }

  function banner(msg, kind) {
    var b = $("wl-banner");
    b.className = "tool-banner" + (kind ? " " + kind : "");
    b.textContent = msg;
  }

  function refreshStorageNote() {
    var info = BML.storageInfo();
    $("storage-chip").textContent = info.mode === "local" ? "LOCAL ONLY" : info.mode === "session" ? "THIS TAB ONLY" : "MEMORY ONLY";
    $("storage-chip").className = "chip " + (info.mode === "local" ? "local" : "unknown");
    $("wl-storage-note").textContent = info.label + ". Nothing is sent to the server.";
  }

  function renderTabs() {
    var host = $("wl-tabs");
    if (!state.lists.length) {
      host.innerHTML = '<span class="muted">No lists.</span>';
      return;
    }
    host.innerHTML = state.lists.map(function (l) {
      var on = l.id === state.activeId;
      return '<button type="button" class="tbtn sm' + (on ? " primary" : "") + '" role="tab" aria-selected="' + on +
        '" data-list="' + BML.esc(l.id) + '">' + BML.esc(l.name) + ' <span class="mono">(' + l.symbols.length + ')</span></button>';
    }).join("");
    Array.prototype.forEach.call(host.querySelectorAll("[data-list]"), function (btn) {
      btn.addEventListener("click", function () {
        state.activeId = btn.getAttribute("data-list");
        state.selected = null;
        save();
        render();
        refreshQuotes();
      });
    });
  }

  function quoteFor(sym) {
    return state.quotes[sym] || null;
  }

  function symbolMeta(sym) {
    return state.catalogueById && state.catalogueById[sym] || null;
  }

  function quoteCells(sym) {
    var q = quoteFor(sym);
    if (!q) {
      return '<td class="num muted">—</td><td class="num muted">—</td><td>' + BML.chip("unknown", "NO QUOTE") +
        '</td><td class="hide-sm meta">Not fetched yet</td>';
    }
    if (q.ltp == null) {
      return '<td class="num muted">—</td><td class="num muted">—</td><td>' + BML.chip(q.status || "unavailable", q.status || "unavailable") +
        '</td><td class="hide-sm meta">' + BML.esc(q.source || "—") + " · " + BML.esc(q.freshness_basis === "fetch_time_only" ? "fetch time only" : (q.source_time ? BML.istStamp(q.source_time) : "time unavailable")) + "</td>";
    }
    var cls = q.pct == null ? "" : q.pct >= 0 ? "up" : "down";
    var src = q.source || "—";
    var time = q.source_time ? BML.istStamp(q.source_time) : (q.freshness_basis === "fetch_time_only" ? "fetch-only · " + BML.ageText(q.age_sec) : "time unavailable");
    return '<td class="num">' + BML.num(q.ltp) + "</td>" +
      '<td class="num ' + cls + '">' + BML.pct(q.pct) + "</td>" +
      "<td>" + BML.chip(q.status || "unknown", q.status || "unknown") + "</td>" +
      '<td class="hide-sm meta">' + BML.esc(src) + " · " + BML.esc(time) + "</td>";
  }

  function renderRows() {
    var list = active();
    var body = $("wl-rows");
    if (!list) {
      $("wl-title").textContent = "Watchlist";
      $("wl-sub").textContent = "No list selected.";
      body.innerHTML = '<tr><td colspan="7" class="empty">Create a list to begin.</td></tr>';
      return;
    }
    $("wl-title").textContent = list.name;
    $("wl-sub").textContent = list.symbols.length + " symbol" + (list.symbols.length === 1 ? "" : "s") +
      " · quotes refresh only while this tab is visible · last refresh " + (state.lastAsOf ? BML.istStamp(state.lastAsOf) : "not yet");
    if (!list.symbols.length) {
      body.innerHTML = '<tr><td colspan="7" class="empty">This list is empty. Add a supported symbol from the catalogue.</td></tr>';
      return;
    }
    body.innerHTML = list.symbols.map(function (sym, i) {
      var meta = symbolMeta(sym);
      var unknown = state.catalogueById && !meta;
      var name = meta && meta.name ? meta.name : (unknown ? "not in the current catalogue" : "");
      var kind = meta ? meta.kind : "unverified";
      var href = kind === "index" ? "/terminal.html" : "/sector.html#/stock/" + encodeURIComponent(sym);
      return '<tr data-sym="' + BML.esc(sym) + '" draggable="true"' +
        (state.selected === sym ? ' style="background:var(--forest-100)"' : "") + '>' +
        '<td class="mono muted">' + (i + 1) + "</td>" +
        '<td><button type="button" class="linkish mono sym" data-select="' + BML.esc(sym) + '" style="font-weight:800">' + BML.esc(sym) + "</button>" +
          '<div class="meta">' + BML.esc(name || kind) + (unknown ? " " + BML.chip("unknown", "UNVERIFIED") : "") + "</div></td>" +
        quoteCells(sym) +
        '<td><div style="display:flex;gap:3px;flex-wrap:wrap">' +
          '<button class="tbtn sm" type="button" data-up="' + i + '" aria-label="Move ' + BML.esc(sym) + ' up"' + (i === 0 ? " disabled" : "") + '>↑</button>' +
          '<button class="tbtn sm" type="button" data-down="' + i + '" aria-label="Move ' + BML.esc(sym) + ' down"' + (i === list.symbols.length - 1 ? " disabled" : "") + '>↓</button>' +
          '<button class="tbtn sm danger" type="button" data-remove="' + BML.esc(sym) + '" aria-label="Remove ' + BML.esc(sym) + '">×</button>' +
        "</div></td></tr>";
    }).join("");

    Array.prototype.forEach.call(body.querySelectorAll("[data-select]"), function (btn) {
      btn.addEventListener("click", function () {
        state.selected = btn.getAttribute("data-select");
        renderRows();
        renderDetail();
      });
    });
    Array.prototype.forEach.call(body.querySelectorAll("[data-up]"), function (btn) {
      btn.addEventListener("click", function () { move(parseInt(btn.getAttribute("data-up"), 10), -1); });
    });
    Array.prototype.forEach.call(body.querySelectorAll("[data-down]"), function (btn) {
      btn.addEventListener("click", function () { move(parseInt(btn.getAttribute("data-down"), 10), 1); });
    });
    Array.prototype.forEach.call(body.querySelectorAll("[data-remove]"), function (btn) {
      btn.addEventListener("click", function () { removeSymbol(btn.getAttribute("data-remove")); });
    });
    bindDrag(body);
  }

  function bindDrag(body) {
    var dragged = null;
    Array.prototype.forEach.call(body.querySelectorAll("tr[draggable]"), function (tr) {
      tr.addEventListener("dragstart", function (e) {
        dragged = tr.getAttribute("data-sym");
        try { e.dataTransfer.setData("text/plain", dragged); e.dataTransfer.effectAllowed = "move"; } catch (err) { /* ignore */ }
      });
      tr.addEventListener("dragover", function (e) {
        if (dragged) { e.preventDefault(); e.dataTransfer.dropEffect = "move"; }
      });
      tr.addEventListener("drop", function (e) {
        e.preventDefault();
        var target = tr.getAttribute("data-sym");
        if (!dragged || !target || dragged === target) return;
        var list = active();
        var from = list.symbols.indexOf(dragged), to = list.symbols.indexOf(target);
        if (from < 0 || to < 0) return;
        list.symbols.splice(to, 0, list.symbols.splice(from, 1)[0]);
        touch(list); save(); renderRows(); renderDetail();
      });
      tr.addEventListener("dragend", function () { dragged = null; });
    });
  }

  function move(index, delta) {
    var list = active();
    if (!list) return;
    var to = index + delta;
    if (to < 0 || to >= list.symbols.length) return;
    list.symbols.splice(to, 0, list.symbols.splice(index, 1)[0]);
    touch(list); save(); renderRows(); renderDetail();
  }

  function removeSymbol(sym) {
    var list = active();
    if (!list) return;
    if (!window.confirm("Remove " + sym + " from “" + list.name + "”? Only this browser copy changes.")) return;
    list.symbols = list.symbols.filter(function (s) { return s !== sym; });
    touch(list); save();
    if (state.selected === sym) state.selected = null;
    render(); refreshQuotes();
  }

  function renderDetail() {
    var host = $("wl-detail");
    var sym = state.selected;
    if (!sym) {
      host.innerHTML = '<div class="empty">Select a row to inspect its quote envelope.</div>';
      return;
    }
    var q = quoteFor(sym);
    var meta = symbolMeta(sym);
    var rows = [
      ["Symbol", sym + (meta && meta.name ? " — " + meta.name : "")],
      ["Catalogue kind", meta ? meta.kind : "not in the current catalogue (not requested)"],
      ["Last", q && q.ltp != null ? "₹" + BML.num(q.ltp) : "—"],
      ["Change", q ? BML.pct(q.pct) : "—"],
      ["Status", q ? (q.status || "unknown") : "no quote"],
      ["Session", q ? (q.session || "—") : "—"],
      ["Source", q ? (q.source || "—") : "—"],
      ["Provider time", q && q.source_time ? BML.istStamp(q.source_time) : "absent"],
      ["Fetch time", q && q.fetch_time ? BML.istStamp(q.fetch_time) : "—"],
      ["Age", q && q.age_sec != null ? BML.ageText(q.age_sec) : "unknown"],
      ["Freshness basis", q ? (q.freshness_basis || "—") : "—"],
      ["Value kind", q ? (q.value_kind || "—") : "—"],
      ["Is live", q ? (q.is_live ? "yes" : "no") : "—"],
      ["Quality flags", q && q.quality && q.quality.length ? q.quality.join(", ") : "none reported"]
    ];
    var href = meta && meta.kind === "index" ? "/terminal.html" : "/sector.html#/stock/" + encodeURIComponent(sym);
    host.innerHTML = '<dl class="kv">' + rows.map(function (r) {
      return "<dt>" + BML.esc(r[0]) + "</dt><dd>" + BML.esc(r[1]) + "</dd>";
    }).join("") + "</dl>" +
      '<p class="tool-note"><a href="' + BML.esc(href) + '">Open ' + BML.esc(sym) + " on the " + (meta && meta.kind === "index" ? "terminal" : "Sector Map") + " →</a> · " +
      "A fetch-time-only quote is not called live just because the request just succeeded.</p>";
  }

  function render() {
    refreshStorageNote();
    renderTabs();
    renderRows();
    renderDetail();
  }

  function refreshQuotes() {
    var list = active();
    if (!list || !list.symbols.length) { renderRows(); return; }
    if (state.loading) return;
    // A quote request is sent only after the server catalogue has validated
    // the symbols. Stored symbols outside it stay visible but are not fetched.
    if (!state.catalogueById) {
      renderRows();
      banner("The symbol catalogue is unavailable, so no quote request was made. Stored lists stay readable and unchanged.", "bad");
      return;
    }
    state.loading = true;
    var syms = list.symbols.filter(function (s) { return !!state.catalogueById[s]; }).slice(0, 150);
    if (!syms.length) {
      state.loading = false;
      renderRows();
      return;
    }
    fetch("/api/tick?syms=" + encodeURIComponent(syms.join(",")), { cache: "no-store" })
      .then(function (r) { if (!r.ok) throw new Error("HTTP " + r.status); return r.json(); })
      .then(function (d) {
        if (!d || d.error) throw new Error((d && d.error) || "bad response");
        var quotes = (d && d.stocks) || {};
        syms.forEach(function (s) { state.quotes[s] = quotes[s] || null; });
        state.lastAsOf = new Date().toISOString();
        renderRows(); renderDetail();
      })
      .catch(function (e) {
        banner("Quote refresh failed: " + e.message + ". Showing the last values; no price is recomputed client-side.", "bad");
      })
      .then(function () { state.loading = false; });
  }

  function loadCatalogue() {
    return fetch("/api/symbols", { cache: "no-store" })
      .then(function (r) { if (!r.ok) throw new Error("HTTP " + r.status); return r.json(); })
      .then(function (d) {
        if (!d || !Array.isArray(d.symbols)) throw new Error("catalogue unavailable");
        state.catalogue = d.symbols;
        state.catalogueById = {};
        d.symbols.forEach(function (row) {
          if (row && validSymbol(row.symbol)) state.catalogueById[row.symbol] = row;
        });
        $("wl-add-help").textContent = d.count + " supported symbols loaded from the server catalogue. Duplicates are ignored.";
        return d;
      })
      .catch(function (e) {
        $("wl-add-help").textContent = "Catalogue unavailable (" + e.message + "). Adding symbols is disabled until it loads; existing local lists are still readable.";
        banner("Symbol catalogue unavailable: " + e.message + ". Existing lists are shown, but new symbols are not accepted.", "bad");
      });
  }

  function fillDatalist(query) {
    if (!state.catalogue) return;
    var q = String(query || "").trim().toUpperCase();
    var rows = state.catalogue.filter(function (r) {
      return !q || r.symbol.indexOf(q) >= 0 || String(r.name || "").toUpperCase().indexOf(q) >= 0;
    }).slice(0, 24);
    $("wl-symbols").innerHTML = rows.map(function (r) {
      return '<option value="' + BML.esc(r.symbol) + '">' + BML.esc((r.name || "") + " · " + (r.kind || "equity")) + "</option>";
    }).join("");
  }

  function addSymbol(ev) {
    ev.preventDefault();
    var input = $("wl-add");
    var raw = String(input.value || "").trim();
    var result = $("wl-add-result");
    if (!state.catalogueById) {
      result.innerHTML = '<span class="severity unavailable">The supported-symbol catalogue is not loaded. Nothing was added.</span>';
      return;
    }
    if (!raw) { result.textContent = "Type a symbol or company name first."; return; }
    var exact = state.catalogueById[raw.toUpperCase()];
    var matches = state.catalogue.filter(function (r) {
      return r.symbol === raw.toUpperCase() || String(r.name || "").toUpperCase() === raw.toUpperCase();
    });
    var row = exact || (matches.length === 1 ? matches[0] : null);
    if (!row) {
      result.innerHTML = '<span class="severity unavailable">“' + BML.esc(raw) + '” is not in the supported catalogue. Check the symbol; nothing was requested.</span>';
      return;
    }
    var list = active();
    if (!list) { result.textContent = "Create a list first."; return; }
    if (list.symbols.indexOf(row.symbol) >= 0) {
      result.innerHTML = '<span class="severity delayed">' + BML.esc(row.symbol) + " is already in “" + BML.esc(list.name) + "”.</span>";
      return;
    }
    if (list.symbols.length >= 100) {
      result.innerHTML = '<span class="severity unavailable">This list is at the local limit of 100 symbols. Remove one first.</span>';
      return;
    }
    list.symbols.push(row.symbol);
    touch(list); save();
    input.value = "";
    result.innerHTML = '<span class="severity fresh">Added ' + BML.esc(row.symbol) + " to “" + BML.esc(list.name) + "”.</span>";
    state.selected = row.symbol;
    render(); refreshQuotes();
  }

  function newList() {
    if (state.lists.length >= 20) { banner("The local limit is 20 lists. Delete one before adding another.", "bad"); return; }
    var name = window.prompt("Name for the new watchlist", "Watchlist " + (state.lists.length + 1));
    if (name == null) return;
    name = name.trim();
    if (!validName(name)) { banner("A list name must be 1–60 characters.", "bad"); return; }
    if (state.lists.some(function (l) { return l.name.toLowerCase() === name.toLowerCase(); })) {
      banner("A list with that name already exists.", "bad"); return;
    }
    var id = slugId();
    state.lists.push({ id: id, name: name, symbols: [], created_at: nowIso(), updated_at: nowIso() });
    state.activeId = id;
    state.selected = null;
    save(); render(); refreshQuotes();
    banner("Created “" + name + "” in this browser only.", "ok");
  }

  function renameList() {
    var list = active();
    if (!list) return;
    var name = window.prompt("Rename this watchlist", list.name);
    if (name == null) return;
    name = name.trim();
    if (!validName(name)) { banner("A list name must be 1–60 characters.", "bad"); return; }
    if (state.lists.some(function (l) { return l.id !== list.id && l.name.toLowerCase() === name.toLowerCase(); })) {
      banner("Another list already uses that name.", "bad"); return;
    }
    list.name = name; touch(list); save(); render();
  }

  function deleteList() {
    var list = active();
    if (!list) return;
    if (!window.confirm("Delete “" + list.name + "” and its " + list.symbols.length + " symbol(s) from this browser? Export first if you want a copy.")) return;
    state.lists = state.lists.filter(function (l) { return l.id !== list.id; });
    if (!state.lists.length) {
      var fresh = starter();
      state.lists = fresh.lists;
      state.activeId = fresh.activeId;
    } else if (state.activeId === list.id) {
      state.activeId = state.lists[0].id;
    }
    state.selected = null;
    save(); render(); refreshQuotes();
    banner("List deleted from this browser only.", "ok");
  }

  function moveList(delta) {
    var i = state.lists.findIndex(function (l) { return l.id === state.activeId; });
    var to = i + delta;
    if (i < 0 || to < 0 || to >= state.lists.length) return;
    state.lists.splice(to, 0, state.lists.splice(i, 1)[0]);
    save(); renderTabs();
  }

  function snapshotForExport() {
    var list = active();
    var out = { as_of: new Date().toISOString(), scope: "active_list", list: list ? list.name : null, quotes: {} };
    (list ? list.symbols : []).forEach(function (s) {
      var q = quoteFor(s);
      if (!q) return;
      out.quotes[s] = {
        ltp: q.ltp, pct: q.pct, status: q.status, session: q.session,
        source: q.source, source_time: q.source_time, fetch_time: q.fetch_time,
        age_sec: q.age_sec, freshness_basis: q.freshness_basis,
        value_kind: q.value_kind, is_live: q.is_live
      };
    });
    return out;
  }

  function exportJson() {
    var payload = BML.envelope("watchlists", { lists: state.lists, activeId: state.activeId }, {
      storage_mode: BML.storageInfo().mode,
      quote_snapshot: snapshotForExport(),
      note: "Watchlists are local user data. Market snapshot fields carry the server quote envelope; no credentials are included."
    });
    var name = "bml-watchlists-" + BML.stampForFile() + ".json";
    BML.download(name, JSON.stringify(payload, null, 2), "application/json");
    banner("Exported every list and a scoped quote snapshot as " + name + ".", "ok");
  }

  function exportCsv() {
    var list = active();
    if (!list) return;
    var columns = [
      { key: "list", label: "List" }, { key: "symbol", label: "Symbol" },
      { key: "name", label: "Name" }, { key: "kind", label: "Kind" },
      { key: "last", label: "Last" }, { key: "pct", label: "Change %" },
      { key: "status", label: "Status" }, { key: "source", label: "Source" },
      { key: "source_time", label: "Provider time" },
      { key: "fetch_time", label: "Fetch time" },
      { key: "age_sec", label: "Age seconds" },
      { key: "freshness_basis", label: "Freshness basis" },
      { key: "value_kind", label: "Value kind" },
      { key: "note", label: "Note" }
    ];
    var rows = list.symbols.map(function (s) {
      var q = quoteFor(s) || {};
      var meta = symbolMeta(s) || {};
      return {
        list: list.name, symbol: s, name: meta.name || "", kind: meta.kind || "unverified",
        last: q.ltp, pct: q.pct, status: q.status || "no_quote", source: q.source || "",
        source_time: q.source_time || "", fetch_time: q.fetch_time || "",
        age_sec: q.age_sec, freshness_basis: q.freshness_basis || "",
        value_kind: q.value_kind || "",
        note: q.source_time ? "" : "provider timestamp absent; do not treat as live"
      };
    });
    var csv = BML.toCsv(columns, rows);
    var name = "bml-watchlist-" + BML.safeName(list.name, "list") + "-" + BML.stampForFile() + ".csv";
    BML.download(name, csv, "text/csv");
    banner("Exported “" + list.name + "” as " + name + ". Formula-looking cells were neutralised.", "ok");
  }

  function copyJson() {
    var text = JSON.stringify(BML.envelope("watchlists", { lists: state.lists, activeId: state.activeId }, {
      storage_mode: BML.storageInfo().mode, quote_snapshot: snapshotForExport()
    }), null, 2);
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(function () {
        banner("Copied the JSON export to the clipboard.", "ok");
      }).catch(function () { banner("Clipboard write was blocked. Use Export JSON instead.", "bad"); });
    } else {
      banner("Clipboard is unavailable here. Use Export JSON instead.", "bad");
    }
  }

  // ---------- import ----------

  function cleanListsFromImport(data, sourceLabel) {
    var rows = [];
    var skipped = [];
    if (data && Array.isArray(data.lists)) {
      data.lists.forEach(function (l) {
        if (!l || !validName(l.name)) { skipped.push("unnamed list"); return; }
        (Array.isArray(l.symbols) ? l.symbols : []).forEach(function (s) {
          rows.push({ list: String(l.name).trim(), symbol: String(s || "").toUpperCase().trim() });
        });
      });
    } else {
      throw new Error("The JSON data has no lists array.");
    }
    return buildLists(rows, skipped, sourceLabel);
  }

  function buildLists(rows, skipped, sourceLabel) {
    var byName = {}, out = [];
    rows.slice(0, 5000).forEach(function (r) {
      if (!validName(r.list) || !validSymbol(r.symbol)) { skipped.push(r.symbol || "invalid row"); return; }
      var sym = r.symbol;
      if (state.catalogueById && !state.catalogueById[sym]) { skipped.push(sym); return; }
      var key = r.list.toLowerCase();
      if (!byName[key]) {
        if (out.length >= 20) { skipped.push(r.list); return; }
        byName[key] = { id: slugId(), name: r.list.trim().slice(0, 60), symbols: [], created_at: nowIso(), updated_at: nowIso() };
        out.push(byName[key]);
      }
      if (byName[key].symbols.indexOf(sym) < 0 && byName[key].symbols.length < 100) byName[key].symbols.push(sym);
    });
    return { lists: out, skipped: skipped, source: sourceLabel };
  }

  function csvToRows(text) {
    var table = BML.parseCsv(text);
    if (!table.length) throw new Error("The CSV is empty.");
    var header = table[0].map(function (h) { return String(h).trim().toLowerCase(); });
    var li = header.indexOf("list"), si = header.indexOf("symbol");
    if (li < 0 || si < 0) throw new Error("CSV needs a header row with List and Symbol columns.");
    var rows = [];
    for (var i = 1; i < table.length; i++) {
      rows.push({ list: table[i][li], symbol: table[i][si] });
    }
    return rows;
  }

  function previewImport(file) {
    var body = $("wl-preview");
    var confirmBtn = $("wl-modal-confirm");
    state.pendingImport = null;
    confirmBtn.disabled = true;
    if (!state.catalogueById) {
      body.innerHTML = '<span class="severity unavailable">The supported-symbol catalogue is not loaded, so an import cannot be validated. Nothing was written.</span>';
      return;
    }
    body.textContent = "Reading…";
    BML.fileText(file, 1536 * 1024).then(function (text) {
      var result;
      if (/^\s*\{/.test(text)) {
        var env = BML.parseEnvelope(text, "watchlists");
        if (!env.ok) throw new Error(env.error);
        result = cleanListsFromImport(env.data, "JSON");
      } else {
        var rows = csvToRows(text);
        var skipped = [];
        result = buildLists(rows, skipped, "CSV");
      }
      var symbols = result.lists.reduce(function (n, l) { return n + l.symbols.length; }, 0);
      if (!result.lists.length || !symbols) throw new Error("No supported symbols were found in that file.");
      state.pendingImport = result;
      var html = '<b>' + BML.esc(result.source) + " preview</b> · " + result.lists.length + " list(s) · " + symbols + " symbol(s).";
      html += '<ul class="tool-list" style="margin-top:8px">' + result.lists.map(function (l) {
        return '<li><span class="grow">' + BML.esc(l.name) + "</span><span class=\"mono\">" + l.symbols.length + " symbols</span></li>";
      }).join("") + "</ul>";
      if (result.skipped.length) {
        html += '<p class="tool-note"><b>' + result.skipped.length + " row(s) skipped:</b> " +
          BML.esc(result.skipped.slice(0, 12).join(", ")) + (result.skipped.length > 12 ? "…" : "") +
          ". Unknown or malformed symbols are never requested.</p>";
      }
      html += '<p class="tool-note"><b>This replaces every local list in this browser.</b> Export first if you need the current copy.</p>';
      body.innerHTML = html;
      confirmBtn.disabled = false;
    }).catch(function (e) {
      body.innerHTML = '<span class="severity unavailable">Import rejected: ' + BML.esc(e.message) + "</span>";
    });
  }

  function openImport() {
    $("wl-modal").classList.add("on");
    $("wl-file").value = "";
    $("wl-preview").textContent = "Choose a file to preview. Nothing is written until you confirm.";
    $("wl-modal-confirm").disabled = true;
    state.pendingImport = null;
    $("wl-file").focus();
  }
  function closeImport() {
    $("wl-modal").classList.remove("on");
    $("wl-import-open").focus();
  }
  function confirmImport() {
    if (!state.pendingImport) return;
    if (!window.confirm("Replace all local watchlists with this import? This cannot be undone unless you exported a copy.")) return;
    state.lists = state.pendingImport.lists;
    state.activeId = state.lists[0].id;
    state.selected = null;
    state.quotes = {};
    save(); closeImport(); render(); refreshQuotes();
    banner("Imported " + state.lists.length + " list(s). Skipped rows were left out; nothing was sent to the server.", "ok");
  }

  // ---------- boot ----------

  function loadLocal() {
    var raw = BML.readJSON(KEY, null);
    var norm = normalize(raw);
    if (!norm) {
      if (raw != null) {
        banner("Stored watchlist data was invalid; a starter list was created. Use Import only with a file you trust.", "bad");
      }
      norm = starter();
      try { BML.writeJSON(KEY, norm); } catch (e) { /* memory fallback */ }
    }
    state.lists = norm.lists;
    state.activeId = norm.activeId;
  }

  $("wl-new-list").addEventListener("click", newList);
  $("wl-rename").addEventListener("click", renameList);
  $("wl-delete-list").addEventListener("click", deleteList);
  $("wl-list-up").addEventListener("click", function () { moveList(-1); });
  $("wl-list-down").addEventListener("click", function () { moveList(1); });
  $("wl-refresh").addEventListener("click", function () { refreshQuotes(); });
  $("wl-add-form").addEventListener("submit", addSymbol);
  $("wl-add").addEventListener("input", function () { fillDatalist(this.value); });
  $("wl-export-json").addEventListener("click", exportJson);
  $("wl-export-csv").addEventListener("click", exportCsv);
  $("wl-copy").addEventListener("click", copyJson);
  $("wl-import-open").addEventListener("click", openImport);
  $("wl-modal-cancel").addEventListener("click", closeImport);
  $("wl-modal-confirm").addEventListener("click", confirmImport);
  $("wl-file").addEventListener("change", function () {
    if (this.files && this.files[0]) previewImport(this.files[0]);
  });
  $("wl-modal").addEventListener("click", function (e) { if (e.target === this) closeImport(); });
  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape" && $("wl-modal").classList.contains("on")) closeImport();
  });
  window.addEventListener("storage", function (e) {
    if (e.key !== KEY) return;
    loadLocal(); render(); refreshQuotes();
    banner("Another tab changed the local lists; this tab reloaded them from browser storage.", "ok");
  });
  document.addEventListener("visibilitychange", function () {
    if (!document.hidden) { refreshQuotes(); }
  });

  loadLocal();
  render();
  banner("Local only: " + BML.storageInfo().label + ". Lists never leave this browser.", BML.storageInfo().mode === "local" ? "ok" : "");
  loadCatalogue().then(function () { fillDatalist(""); renderRows(); refreshQuotes(); });
  state.timer = setInterval(function () { if (!document.hidden) refreshQuotes(); }, 15000);
})();
