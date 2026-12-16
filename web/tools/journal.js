/* Private browser-local journal. Entries never leave this device. */
(function () {
  "use strict";
  var $ = function (id) { return document.getElementById(id); };
  var KEY = "bml_journal_v1";
  var DRAFT_KEY = "bml_journal_draft_v1";
  var MAX_ENTRIES = 2000;
  var state = {
    entries: [], catalogue: null, catalogueById: null,
    editing: null, pendingReplay: null, pendingImport: null
  };

  function todayIST() {
    try {
      return new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" }).format(new Date());
    } catch (e) { return new Date().toISOString().slice(0, 10); }
  }
  function nowIso() { return new Date().toISOString(); }
  function str(v, max) { return String(v == null ? "" : v).slice(0, max || 4000); }
  function parseNum(v) {
    if (v === "" || v == null) return null;
    var n = Number(v);
    return isFinite(n) && n >= 0 ? n : null;
  }
  function validDate(s) { return /^\d{4}-\d{2}-\d{2}$/.test(String(s || "")); }
  function validSymbol(s) { return /^[A-Z0-9][A-Z0-9&._-]{0,29}$/.test(String(s || "")); }
  function sideWord(s) {
    return ({ long: "Long", short: "Short", observe: "Observe", wait: "No trade" })[s] || "Observe";
  }
  function sideChip(s) {
    var cls = s === "long" ? "fresh" : s === "short" ? "holiday" : s === "wait" ? "closed" : "unknown";
    return '<span class="chip ' + cls + '">' + BML.esc(sideWord(s).toUpperCase()) + "</span>";
  }
  function paragraphs(text) {
    var safe = BML.esc(text || "");
    return safe ? safe.replace(/\n/g, "<br>") : '<span class="muted">—</span>';
  }
  function tagsFrom(value) {
    var seen = {}, out = [];
    String(value || "").split(",").forEach(function (t) {
      t = t.trim().slice(0, 24);
      if (!t || seen[t.toLowerCase()]) return;
      seen[t.toLowerCase()] = true;
      if (out.length < 10) out.push(t);
    });
    return out;
  }

  function cleanSnapshot(raw) {
    if (!raw || typeof raw !== "object") return null;
    return {
      as_of: str(raw.as_of, 40),
      symbol: str(raw.symbol, 30),
      status: str(raw.status, 24),
      session: str(raw.session, 24),
      source: str(raw.source, 40),
      source_time: str(raw.source_time, 40),
      fetch_time: str(raw.fetch_time, 40),
      age_sec: parseNum(raw.age_sec),
      freshness_basis: str(raw.freshness_basis, 30),
      value_kind: str(raw.value_kind, 40),
      ltp: parseNum(raw.ltp),
      pct: parseNum(raw.pct),
      note: str(raw.note, 400)
    };
  }
  function cleanReplay(raw) {
    if (!raw || typeof raw !== "object") return null;
    return {
      symbol: str(raw.symbol, 30),
      tf: str(raw.tf, 10),
      session_date: str(raw.session_date, 20),
      captured_at: str(raw.captured_at, 40),
      note: str(raw.note, 400)
    };
  }

  function normalizeEntry(raw) {
    if (!raw || typeof raw !== "object") return null;
    var symbol = str(raw.symbol, 30).toUpperCase().trim();
    if (!validSymbol(symbol)) return null;
    var date = validDate(raw.date) ? raw.date : todayIST();
    var tags = Array.isArray(raw.tags) ? tagsFrom(raw.tags.join(",")) : tagsFrom(raw.tags);
    return {
      id: (typeof raw.id === "string" && /^[A-Za-z0-9_-]{1,90}$/.test(raw.id)) ? raw.id : BML.uid("je"),
      created_at: str(raw.created_at, 40) || nowIso(),
      updated_at: str(raw.updated_at, 40) || nowIso(),
      date: date,
      symbol: symbol,
      setup: str(raw.setup, 180),
      side: ["long", "short", "observe", "wait"].indexOf(raw.side) >= 0 ? raw.side : "observe",
      entry: parseNum(raw.entry),
      exit: parseNum(raw.exit),
      thesis: str(raw.thesis, 4000),
      risk: str(raw.risk, 120),
      exit_reason: str(raw.exit_reason, 2000),
      review: str(raw.review, 4000),
      notes: str(raw.notes, 4000),
      tags: tags,
      snapshot: cleanSnapshot(raw.snapshot),
      replay: cleanReplay(raw.replay),
      paper_only: true
    };
  }

  function banner(msg, kind) {
    var b = $("j-banner");
    b.className = "tool-banner" + (kind ? " " + kind : "");
    b.textContent = msg;
  }
  function storageLabel() {
    var info = BML.storageInfo();
    $("j-storage-chip").textContent = info.mode === "local" ? "LOCAL ONLY" : info.mode === "session" ? "THIS TAB ONLY" : "MEMORY ONLY";
    $("j-storage-chip").className = "chip " + (info.mode === "local" ? "local" : "unknown");
    return info;
  }

  function saveLocal() {
    var ok = BML.writeJSON(KEY, { version: 1, entries: state.entries });
    if (!ok) banner("Storage write failed — this tab keeps the journal in memory, but entries will disappear when it closes.", "bad");
  }

  function loadLocal() {
    var raw = BML.readJSON(KEY, null);
    if (raw == null) { state.entries = []; return; }
    if (!raw || !Array.isArray(raw.entries)) {
      state.entries = [];
      banner("Stored journal data was invalid and could not be read. Nothing was deleted until you save a new entry; export/import can repair it.", "bad");
      return;
    }
    var out = [], ids = {};
    raw.entries.slice(0, MAX_ENTRIES).forEach(function (e) {
      var n = normalizeEntry(e);
      if (!n || ids[n.id]) return;
      ids[n.id] = true;
      out.push(n);
    });
    state.entries = out;
    if (raw.entries.length > out.length) {
      banner((raw.entries.length - out.length) + " malformed or duplicate local entr" + ((raw.entries.length - out.length) === 1 ? "y was" : "ies were") + " skipped while loading. Valid entries are intact.", "bad");
    }
  }

  function sortEntries(list) {
    return list.slice().sort(function (a, b) {
      if (a.date !== b.date) return a.date < b.date ? 1 : -1;
      return String(b.created_at).localeCompare(String(a.created_at));
    });
  }

  function matches(entry) {
    var q = $("j-search").value.trim().toLowerCase();
    var tag = $("j-filter-tag").value.trim().toLowerCase();
    if (tag) {
      tag = tag.replace(/^#/, "");
      if (!(entry.tags || []).some(function (t) { return t.toLowerCase().indexOf(tag) >= 0; })) return false;
    }
    if (!q) return true;
    var hay = [entry.symbol, entry.setup, entry.thesis, entry.risk, entry.exit_reason,
      entry.review, entry.notes, (entry.tags || []).join(" "), sideWord(entry.side)].join(" ").toLowerCase();
    return hay.indexOf(q) >= 0;
  }

  function renderStats(list) {
    var all = state.entries;
    var tagSet = {};
    all.forEach(function (e) { (e.tags || []).forEach(function (t) { tagSet[t.toLowerCase()] = 1; }); });
    var dates = all.map(function (e) { return e.date; }).sort();
    var bits = [
      '<span class="chip">' + all.length + " ENTRIES</span>",
      '<span class="chip local">' + list.length + " SHOWN</span>",
      '<span class="chip">' + Object.keys(tagSet).length + " TAGS</span>"
    ];
    if (dates.length) bits.push('<span class="chip">' + BML.esc(dates[0]) + " → " + BML.esc(dates[dates.length - 1]) + "</span>");
    $("j-stats").innerHTML = bits.join("");
  }

  function snapshotBlock(e) {
    var s = e.snapshot;
    if (!s) return "";
    var rows = [
      ["Captured at", s.as_of ? BML.istStamp(s.as_of) : "—"],
      ["Symbol", s.symbol || e.symbol],
      ["Last", s.ltp == null ? "—" : "₹" + BML.num(s.ltp)],
      ["Change", s.pct == null ? "—" : BML.pct(s.pct)],
      ["Status", s.status || "unknown"],
      ["Source", s.source || "—"],
      ["Provider time", s.source_time ? BML.istStamp(s.source_time) : "absent"],
      ["Fetch time", s.fetch_time ? BML.istStamp(s.fetch_time) : "—"],
      ["Freshness basis", s.freshness_basis || "—"],
      ["Note", s.note || "Frozen at save; not refreshed."]
    ];
    return '<div style="margin-top:10px;border-top:1px solid var(--line2);padding-top:9px">' +
      '<div class="tchips" style="margin-bottom:7px"><span class="chip unknown">FROZEN SNAPSHOT</span><span class="chip">NOT REFRESHED</span></div>' +
      '<dl class="kv">' + rows.map(function (r) {
        return "<dt>" + BML.esc(r[0]) + "</dt><dd>" + BML.esc(r[1]) + "</dd>";
      }).join("") + "</dl></div>";
  }

  function replayBlock(e) {
    var r = e.replay;
    if (!r) return "";
    return '<div style="margin-top:10px;border-top:1px solid var(--line2);padding-top:9px">' +
      '<div class="tchips" style="margin-bottom:7px"><span class="chip closed">REPLAY CONTEXT</span>' +
      '<span class="chip">' + BML.esc(r.tf || "") + "</span></div>" +
      '<div class="tool-note">' + BML.esc((r.session_date || "session") + " · " + (r.symbol || e.symbol) + " · " + (r.note || "Historical replay — not live.")) + "</div></div>";
  }

  function renderList() {
    var host = $("j-list");
    var list = sortEntries(state.entries.filter(matches));
    renderStats(list);
    if (!state.entries.length) {
      host.innerHTML = '<div class="tool-card"><div class="empty">No entries yet. Write the first one — a paper trade or a plain observation. Entries stay in this browser.</div></div>';
      return;
    }
    if (!list.length) {
      host.innerHTML = '<div class="tool-card"><div class="empty">No entry matches that search or tag. Clear the filters to see all ' + state.entries.length + " entries.</div></div>";
      return;
    }
    host.innerHTML = list.map(function (e) {
      var meta = [e.entry != null ? "Entry ₹" + BML.num(e.entry) : null,
        e.exit != null ? "Exit ₹" + BML.num(e.exit) : null,
        e.risk ? "Risk " + e.risk : null].filter(Boolean).join(" · ");
      var tags = (e.tags || []).map(function (t) {
        return '<button type="button" class="chip" data-tag="' + BML.esc(t) + '">#' + BML.esc(t) + "</button>";
      }).join(" ");
      return '<article class="tool-card" style="margin-bottom:12px" data-entry="' + BML.esc(e.id) + '">' +
        '<div style="display:flex;justify-content:space-between;gap:8px;flex-wrap:wrap;align-items:flex-start">' +
          '<div><div class="tchips">' + sideChip(e.side) + '<span class="chip paper">PAPER ONLY</span>' +
            '<span class="chip">' + BML.esc(e.date) + "</span></div>" +
            "<h3 style=\"margin:8px 0 2px\">" + BML.esc(e.symbol) + (e.setup ? " · " + BML.esc(e.setup) : "") + "</h3>" +
            '<div class="meta">' + BML.esc(meta || "No prices recorded") + " · saved " + BML.esc(BML.istStamp(e.created_at)) + "</div></div>" +
          '<div class="tool-actions">' +
            '<button class="tbtn sm" type="button" data-edit="' + BML.esc(e.id) + '">Edit</button>' +
            '<button class="tbtn sm danger" type="button" data-delete="' + BML.esc(e.id) + '">Delete</button>' +
          "</div>" +
        "</div>" +
        (e.thesis ? '<div style="margin-top:9px"><b style="font-size:11px;color:var(--soft)">THESIS</b><div style="font-size:12.5px;line-height:1.55;color:var(--muted)">' + paragraphs(e.thesis) + "</div></div>" : "") +
        (e.exit_reason ? '<div style="margin-top:8px"><b style="font-size:11px;color:var(--soft)">EXIT REASON</b><div style="font-size:12.5px;line-height:1.55;color:var(--muted)">' + paragraphs(e.exit_reason) + "</div></div>" : "") +
        (e.review ? '<div style="margin-top:8px"><b style="font-size:11px;color:var(--soft)">REVIEW</b><div style="font-size:12.5px;line-height:1.55;color:var(--muted)">' + paragraphs(e.review) + "</div></div>" : "") +
        (e.notes ? '<div style="margin-top:8px"><b style="font-size:11px;color:var(--soft)">NOTES</b><div style="font-size:12.5px;line-height:1.55;color:var(--muted)">' + paragraphs(e.notes) + "</div></div>" : "") +
        (tags ? '<div class="tchips" style="margin-top:9px">' + tags + "</div>" : "") +
        snapshotBlock(e) + replayBlock(e) +
        "</article>";
    }).join("");

    Array.prototype.forEach.call(host.querySelectorAll("[data-edit]"), function (btn) {
      btn.addEventListener("click", function () { startEdit(btn.getAttribute("data-edit")); });
    });
    Array.prototype.forEach.call(host.querySelectorAll("[data-delete]"), function (btn) {
      btn.addEventListener("click", function () { deleteEntry(btn.getAttribute("data-delete")); });
    });
    Array.prototype.forEach.call(host.querySelectorAll("[data-tag]"), function (btn) {
      btn.addEventListener("click", function () {
        $("j-filter-tag").value = btn.getAttribute("data-tag");
        renderList();
      });
    });
  }

  function fillForm(e) {
    $("j-id").value = e ? e.id : "";
    $("j-date").value = e ? e.date : todayIST();
    $("j-symbol").value = e ? e.symbol : "";
    $("j-setup").value = e ? e.setup : "";
    $("j-side").value = e ? e.side : "observe";
    $("j-entry").value = e && e.entry != null ? e.entry : "";
    $("j-exit").value = e && e.exit != null ? e.exit : "";
    $("j-risk").value = e ? e.risk : "";
    $("j-thesis").value = e ? e.thesis : "";
    $("j-exit-reason").value = e ? e.exit_reason : "";
    $("j-review").value = e ? e.review : "";
    $("j-notes").value = e ? e.notes : "";
    $("j-tags").value = e ? (e.tags || []).join(", ") : "";
  }

  function resetForm() {
    state.editing = null;
    state.pendingReplay = null;
    $("j-form").reset();
    $("j-id").value = "";
    $("j-date").value = todayIST();
    $("j-side").value = "observe";
    $("j-form-title").textContent = "New entry";
    $("j-cancel").hidden = true;
    $("j-snapshot-note").textContent = "On save, the page may request one quote for the symbol to freeze the snapshot. The journal text itself is never sent anywhere.";
    $("j-draft").hidden = true;
  }

  function startEdit(id) {
    var e = state.entries.filter(function (x) { return x.id === id; })[0];
    if (!e) return;
    state.editing = e;
    state.pendingReplay = e.replay || null;
    fillForm(e);
    $("j-form-title").textContent = "Edit entry";
    $("j-cancel").hidden = false;
    $("j-snapshot-note").textContent = "Editing keeps the original snapshot frozen at first save. A new snapshot is never taken on edit.";
    $("j-form-card").scrollIntoView({ behavior: "smooth", block: "start" });
    $("j-symbol").focus();
  }

  function deleteEntry(id) {
    var e = state.entries.filter(function (x) { return x.id === id; })[0];
    if (!e) return;
    if (!window.confirm("Delete the " + e.date + " " + e.symbol + " entry? This removes it from this browser and cannot be undone unless you exported a copy.")) return;
    state.entries = state.entries.filter(function (x) { return x.id !== id; });
    if (state.editing && state.editing.id === id) resetForm();
    saveLocal(); renderList();
    banner("Entry deleted from this browser.", "ok");
  }

  function captureSnapshot(symbol) {
    var at = nowIso();
    if (state.pendingReplay) {
      return Promise.resolve({
        as_of: at, symbol: symbol, status: "historical_replay", session: "replay",
        note: "Historical replay context: no live quote was requested. The replay session is frozen in the entry's replay field."
      });
    }
    if (!state.catalogueById || !state.catalogueById[symbol]) {
      return Promise.resolve({
        as_of: at, symbol: symbol, status: "not_requested",
        note: "Symbol is not in the quote catalogue, so no market request was made. The journal entry is still saved."
      });
    }
    return fetch("/api/tick?syms=" + encodeURIComponent(symbol), { cache: "no-store" })
      .then(function (r) { if (!r.ok) throw new Error("HTTP " + r.status); return r.json(); })
      .then(function (d) {
        var q = d && d.stocks && d.stocks[symbol];
        if (!q) throw new Error("no quote returned");
        return cleanSnapshot({
          as_of: at, symbol: symbol, ltp: q.ltp, pct: q.pct, status: q.status || "unknown",
          session: q.session, source: q.source, source_time: q.source_time,
          fetch_time: q.fetch_time, age_sec: q.age_sec, freshness_basis: q.freshness_basis,
          value_kind: q.value_kind,
          note: "Frozen quote envelope captured at save time. It is not refreshed inside the entry."
        });
      })
      .catch(function (e) {
        return {
          as_of: at, symbol: symbol, status: "unavailable",
          note: "Snapshot capture failed (" + e.message + "). The entry was still saved; no value was invented."
        };
      });
  }

  function onSubmit(ev) {
    ev.preventDefault();
    var symbol = $("j-symbol").value.trim().toUpperCase();
    var date = $("j-date").value;
    if (!validSymbol(symbol)) { banner("Enter a valid symbol (letters, digits, &, ., _, -).", "bad"); $("j-symbol").focus(); return; }
    if (!validDate(date)) { banner("Choose a valid date.", "bad"); $("j-date").focus(); return; }
    var entryRaw = $("j-entry").value.trim(), exitRaw = $("j-exit").value.trim();
    if ((entryRaw && parseNum(entryRaw) == null) || (exitRaw && parseNum(exitRaw) == null)) {
      banner("Entry and exit must be non-negative numbers when provided.", "bad"); return;
    }
    var wasEditing = state.editing;
    var base = {
      date: date, symbol: symbol, setup: $("j-setup").value, side: $("j-side").value,
      entry: parseNum(entryRaw), exit: parseNum(exitRaw),
      thesis: $("j-thesis").value, risk: $("j-risk").value,
      exit_reason: $("j-exit-reason").value, review: $("j-review").value,
      notes: $("j-notes").value, tags: tagsFrom($("j-tags").value)
    };
    var btn = $("j-save");
    btn.disabled = true;
    btn.textContent = "Saving…";
    var done = function (snapshot) {
      if (wasEditing) {
        wasEditing.date = base.date; wasEditing.symbol = base.symbol; wasEditing.setup = base.setup;
        wasEditing.side = base.side; wasEditing.entry = base.entry; wasEditing.exit = base.exit;
        wasEditing.thesis = base.thesis; wasEditing.risk = base.risk;
        wasEditing.exit_reason = base.exit_reason; wasEditing.review = base.review;
        wasEditing.notes = base.notes; wasEditing.tags = base.tags;
        wasEditing.updated_at = nowIso();
        // snapshot and replay stay exactly as first captured
        banner("Entry updated. The original snapshot remains frozen.", "ok");
      } else {
        var entry = normalizeEntry({
          id: BML.uid("je"), created_at: nowIso(), updated_at: nowIso(),
          date: base.date, symbol: base.symbol, setup: base.setup, side: base.side,
          entry: base.entry, exit: base.exit, thesis: base.thesis, risk: base.risk,
          exit_reason: base.exit_reason, review: base.review, notes: base.notes,
          tags: base.tags, snapshot: snapshot, replay: state.pendingReplay
        });
        state.entries.unshift(entry);
        banner(snapshot && snapshot.status === "not_requested"
          ? "Entry saved with no market request (symbol not in the quote catalogue)."
          : "Entry saved with a frozen market snapshot. Still paper-only.", "ok");
      }
      if (state.entries.length > MAX_ENTRIES) state.entries = sortEntries(state.entries).slice(0, MAX_ENTRIES);
      BML.remove(DRAFT_KEY);
      saveLocal();
      btn.disabled = false; btn.textContent = "Save entry";
      resetForm(); renderList();
    };
    if (wasEditing) { done(null); return; }
    captureSnapshot(symbol).then(done);
  }

  // ---------- export / import ----------

  function exportJson() {
    var payload = BML.envelope("journal", { entries: state.entries }, {
      count: state.entries.length,
      storage_mode: BML.storageInfo().mode,
      privacy: "Browser-local only. No server storage, analytics or remote log receives this journal.",
      note: "Snapshots are the frozen quote envelopes captured at save time; they are historical records, not live quotes."
    });
    var name = "bml-journal-" + BML.stampForFile() + ".json";
    BML.download(name, JSON.stringify(payload, null, 2), "application/json");
    banner("Exported " + state.entries.length + " entr" + (state.entries.length === 1 ? "y" : "ies") + " as " + name + ".", "ok");
  }

  function exportCsv() {
    var columns = [
      { key: "date", label: "Date" }, { key: "symbol", label: "Symbol" },
      { key: "side", label: "Side" }, { key: "setup", label: "Setup" },
      { key: "entry", label: "Entry" }, { key: "exit", label: "Exit" },
      { key: "risk", label: "Risk" }, { key: "thesis", label: "Thesis" },
      { key: "exit_reason", label: "Exit reason" }, { key: "review", label: "Review" },
      { key: "notes", label: "Notes" }, { key: "tags", label: "Tags" },
      { key: "snapshot_status", label: "Snapshot status" },
      { key: "snapshot_ltp", label: "Snapshot last" },
      { key: "snapshot_at", label: "Snapshot captured at" },
      { key: "snapshot_source", label: "Snapshot source" },
      { key: "snapshot_source_time", label: "Snapshot provider time" },
      { key: "replay_session", label: "Replay session" }
    ];
    var rows = sortEntries(state.entries).map(function (e) {
      var s = e.snapshot || {};
      return {
        date: e.date, symbol: e.symbol, side: sideWord(e.side), setup: e.setup,
        entry: e.entry, exit: e.exit, risk: e.risk, thesis: e.thesis,
        exit_reason: e.exit_reason, review: e.review, notes: e.notes,
        tags: (e.tags || []).join("; "),
        snapshot_status: s.status || "", snapshot_ltp: s.ltp,
        snapshot_at: s.as_of || "", snapshot_source: s.source || "",
        snapshot_source_time: s.source_time || "",
        replay_session: e.replay && e.replay.session_date || ""
      };
    });
    var csv = BML.toCsv(columns, rows);
    var name = "bml-journal-" + BML.stampForFile() + ".csv";
    BML.download(name, csv, "text/csv");
    banner("Exported " + rows.length + " entr" + (rows.length === 1 ? "y" : "ies") + " as CSV. Snapshots are included as frozen fields.", "ok");
  }

  function copyJson() {
    var text = JSON.stringify(BML.envelope("journal", { entries: state.entries }, {
      count: state.entries.length, storage_mode: BML.storageInfo().mode
    }), null, 2);
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(function () {
        banner("Copied the journal JSON to the clipboard. It includes private notes — paste carefully.", "ok");
      }).catch(function () { banner("Clipboard write was blocked. Use Export JSON instead.", "bad"); });
    } else {
      banner("Clipboard is unavailable here. Use Export JSON instead.", "bad");
    }
  }

  function entriesFromJson(data) {
    var raw = Array.isArray(data) ? data : (data && Array.isArray(data.entries) ? data.entries : null);
    if (!raw) throw new Error("The JSON has no entries array.");
    var out = [], skipped = [], ids = {};
    raw.slice(0, MAX_ENTRIES).forEach(function (e) {
      var n = normalizeEntry(e);
      if (!n || ids[n.id]) { skipped.push((e && e.symbol) || "invalid entry"); return; }
      ids[n.id] = true;
      out.push(n);
    });
    return { entries: out, skipped: skipped };
  }

  function entriesFromCsv(text) {
    var table = BML.parseCsv(text);
    if (!table.length) throw new Error("The CSV is empty.");
    var header = table[0].map(function (h) { return String(h).trim().toLowerCase(); });
    function idx(names) {
      for (var i = 0; i < names.length; i++) if (header.indexOf(names[i]) >= 0) return header.indexOf(names[i]);
      return -1;
    }
    var map = {
      date: idx(["date"]), symbol: idx(["symbol"]), side: idx(["side"]),
      setup: idx(["setup", "setup / context"]), entry: idx(["entry"]), exit: idx(["exit"]),
      risk: idx(["risk", "risk / size"]), thesis: idx(["thesis"]),
      exit_reason: idx(["exit reason"]), review: idx(["review"]), notes: idx(["notes"]),
      tags: idx(["tags"])
    };
    if (map.date < 0 || map.symbol < 0) throw new Error("CSV needs at least Date and Symbol columns.");
    var out = [], skipped = [], seen = {};
    for (var r = 1; r < table.length; r++) {
      var row = table[r];
      var date = map.date >= 0 ? row[map.date] : "";
      var symbol = map.symbol >= 0 ? String(row[map.symbol] || "").toUpperCase().trim() : "";
      if (!validDate(date) || !validSymbol(symbol)) { skipped.push(symbol || "row " + (r + 1)); continue; }
      var key = date + "|" + symbol + "|" + (row[map.setup] || "") + "|" + (row[map.thesis] || "");
      if (seen[key]) { skipped.push(symbol + " (duplicate)"); continue; }
      seen[key] = true;
      var side = String(row[map.side] || "observe").toLowerCase();
      side = side === "long" || side === "short" || side === "wait" ? side : "observe";
      out.push(normalizeEntry({
        id: BML.uid("je"), created_at: nowIso(), updated_at: nowIso(),
        date: date, symbol: symbol, side: side,
        setup: row[map.setup] || "", entry: row[map.entry] || "", exit: row[map.exit] || "",
        risk: row[map.risk] || "", thesis: row[map.thesis] || "",
        exit_reason: row[map.exit_reason] || "", review: row[map.review] || "",
        notes: row[map.notes] || "", tags: tagsFrom(row[map.tags] || ""),
        snapshot: null, replay: null
      }));
    }
    return { entries: out, skipped: skipped };
  }

  function previewImport(file) {
    var host = $("j-preview"), btn = $("j-modal-confirm");
    state.pendingImport = null;
    btn.disabled = true;
    host.textContent = "Reading…";
    BML.fileText(file, 2 * 1024 * 1024).then(function (text) {
      var result;
      if (/^\s*[\[{]/.test(text)) {
        var env = BML.parseEnvelope(text, "journal");
        if (!env.ok) throw new Error(env.error);
        result = entriesFromJson(env.data);
      } else {
        result = entriesFromCsv(text);
      }
      if (!result.entries.length) throw new Error("No valid entries were found in that file.");
      state.pendingImport = result;
      var dates = result.entries.map(function (e) { return e.date; }).sort();
      var html = '<b>Import preview</b> · ' + result.entries.length + " entr" + (result.entries.length === 1 ? "y" : "ies") +
        " · " + BML.esc(dates[0]) + " → " + BML.esc(dates[dates.length - 1]) + ".";
      if (result.skipped.length) {
        html += '<p class="tool-note"><b>' + result.skipped.length + " row(s) skipped:</b> " +
          BML.esc(result.skipped.slice(0, 10).join(", ")) + (result.skipped.length > 10 ? "…" : "") + "</p>";
      }
      html += '<p class="tool-note"><b>This replaces every journal entry in this browser.</b> Export the current journal first if you need it.</p>';
      host.innerHTML = html;
      btn.disabled = false;
    }).catch(function (e) {
      host.innerHTML = '<span class="severity unavailable">Import rejected: ' + BML.esc(e.message) + "</span>";
    });
  }

  function openImport() {
    $("j-modal").classList.add("on");
    $("j-file").value = "";
    $("j-preview").textContent = "Choose a file to preview. Nothing is written until you confirm.";
    $("j-modal-confirm").disabled = true;
    state.pendingImport = null;
    $("j-file").focus();
  }
  function closeImport() {
    $("j-modal").classList.remove("on");
    $("j-import-open").focus();
  }
  function confirmImport() {
    if (!state.pendingImport) return;
    if (!window.confirm("Replace all local journal entries with this import? This cannot be undone unless you exported a copy.")) return;
    state.entries = state.pendingImport.entries;
    state.editing = null;
    BML.remove(DRAFT_KEY);
    saveLocal(); closeImport(); resetForm(); renderList();
    banner("Imported " + state.entries.length + " entr" + (state.entries.length === 1 ? "y" : "ies") + ". Skipped rows were left out.", "ok");
  }

  // ---------- replay draft ----------

  function loadDraft() {
    var d = BML.readJSON(DRAFT_KEY, null);
    if (!d || typeof d !== "object") return;
    var symbol = str(d.symbol, 30).toUpperCase();
    if (validSymbol(symbol)) $("j-symbol").value = symbol;
    if (validDate(d.date)) $("j-date").value = d.date;
    if (d.setup) $("j-setup").value = str(d.setup, 180);
    if (d.notes) $("j-notes").value = str(d.notes, 4000);
    state.pendingReplay = cleanReplay(d.replay) || {
      symbol: symbol, tf: str(d.tf, 10), session_date: str(d.session_date, 20),
      captured_at: nowIso(), note: "Historical replay — not live."
    };
    var host = $("j-draft");
    host.hidden = false;
    host.className = "tool-banner";
    host.innerHTML = "<span><b>Replay draft loaded</b> — " + BML.esc(symbol || "symbol") + " " +
      BML.esc(state.pendingReplay.session_date || "") + " (" + BML.esc(state.pendingReplay.tf || "") + "). Review it before saving.</span>" +
      '<button class="tbtn sm" type="button" id="j-draft-discard">Discard draft</button>';
    $("j-draft-discard").addEventListener("click", function () {
      BML.remove(DRAFT_KEY);
      host.hidden = true;
      resetForm();
    });
  }

  function loadCatalogue() {
    fetch("/api/symbols", { cache: "no-store" })
      .then(function (r) { if (!r.ok) throw new Error("HTTP " + r.status); return r.json(); })
      .then(function (d) {
        if (!d || !Array.isArray(d.symbols)) throw new Error("bad catalogue");
        state.catalogue = d.symbols;
        state.catalogueById = {};
        d.symbols.forEach(function (row) {
          if (row && validSymbol(row.symbol)) state.catalogueById[row.symbol] = row;
        });
        $("j-symbols").innerHTML = d.symbols.slice(0, 600).map(function (row) {
          return '<option value="' + BML.esc(row.symbol) + '">' + BML.esc(row.name || "") + "</option>";
        }).join("");
      })
      .catch(function () {
        $("j-snapshot-note").textContent = "The quote catalogue is unavailable; entries still save, but no snapshot will be requested. Nothing is invented.";
      });
  }

  // ---------- boot ----------

  $("j-form").addEventListener("submit", onSubmit);
  $("j-cancel").addEventListener("click", function () { resetForm(); renderList(); });
  $("j-reset").addEventListener("click", function () { resetForm(); });
  $("j-search").addEventListener("input", renderList);
  $("j-filter-tag").addEventListener("input", renderList);
  $("j-export-json").addEventListener("click", exportJson);
  $("j-export-csv").addEventListener("click", exportCsv);
  $("j-copy").addEventListener("click", copyJson);
  $("j-import-open").addEventListener("click", openImport);
  $("j-modal-cancel").addEventListener("click", closeImport);
  $("j-modal-confirm").addEventListener("click", confirmImport);
  $("j-file").addEventListener("change", function () { if (this.files && this.files[0]) previewImport(this.files[0]); });
  $("j-modal").addEventListener("click", function (e) { if (e.target === this) closeImport(); });
  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape" && $("j-modal").classList.contains("on")) closeImport();
  });
  window.addEventListener("storage", function (e) {
    if (e.key !== KEY) return;
    loadLocal(); renderList();
    banner("Another tab changed the journal; this tab reloaded it from browser storage.", "ok");
  });

  storageLabel();
  loadLocal();
  $("j-date").value = todayIST();
  renderList();
  banner(state.entries.length + " local entr" + (state.entries.length === 1 ? "y" : "ies") + " loaded. " + BML.storageInfo().label + ".", "ok");
  loadDraft();
  loadCatalogue();
})();
