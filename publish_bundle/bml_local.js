/* Bharat Market Lab — shared local-first data helpers for the tool pages.
 *
 * Everything here runs in the browser. Watchlists and journal entries are
 * stored in localStorage (sessionStorage or memory when that is unavailable)
 * and are never sent to the server. Export helpers neutralise spreadsheet
 * formula prefixes, imports are size/type/schema checked, and every UI string
 * is escaped before it reaches innerHTML.
 */
(function (global) {
  "use strict";

  var PREFIX = "bml.";
  var memory = {};
  var store = null;
  var mode = "none";

  try {
    var probe = "__bml_probe__";
    global.localStorage.setItem(probe, "1");
    global.localStorage.removeItem(probe);
    store = global.localStorage;
    mode = "local";
  } catch (e1) {
    try {
      var probe2 = "__bml_probe__";
      global.sessionStorage.setItem(probe2, "1");
      global.sessionStorage.removeItem(probe2);
      store = global.sessionStorage;
      mode = "session";
    } catch (e2) {
      store = null;
      mode = "none";
    }
  }

  var MODE_LABEL = {
    local: "Saved in this browser (localStorage)",
    session: "This tab only (localStorage blocked, sessionStorage in use)",
    none: "Memory only (storage blocked — data disappears when this tab closes)"
  };

  function storageInfo() {
    return { mode: mode, label: MODE_LABEL[mode] || MODE_LABEL.none };
  }

  function getRaw(key) {
    try {
      return store ? store.getItem(key) : (Object.prototype.hasOwnProperty.call(memory, key) ? memory[key] : null);
    } catch (e) {
      return null;
    }
  }

  function setRaw(key, value) {
    try {
      if (store) store.setItem(key, value);
      else memory[key] = value;
      return true;
    } catch (e) {
      // Quota or a late storage revocation: fall back to memory for this tab.
      store = null;
      mode = "none";
      memory[key] = value;
      return false;
    }
  }

  function removeRaw(key) {
    try {
      if (store) store.removeItem(key);
      delete memory[key];
      return true;
    } catch (e) {
      delete memory[key];
      return false;
    }
  }

  function readJSON(key, fallback) {
    var raw = getRaw(key);
    if (raw == null) return fallback;
    try { return JSON.parse(raw); } catch (e) { return fallback; }
  }

  function writeJSON(key, value) {
    try { return setRaw(key, JSON.stringify(value)); } catch (e) { return false; }
  }

  function esc(value) {
    return String(value == null ? "" : value).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }

  function uid(prefix) {
    var rnd;
    try {
      if (global.crypto && global.crypto.randomUUID) rnd = global.crypto.randomUUID();
    } catch (e) { /* older browsers */ }
    if (!rnd) rnd = Date.now().toString(36) + "-" + Math.random().toString(36).slice(2, 10);
    return (prefix || "id") + "-" + rnd;
  }

  function isoNow() { return new Date().toISOString(); }

  function istStamp(value) {
    var d = value instanceof Date ? value : new Date(value);
    if (isNaN(d.getTime())) return "—";
    try {
      return new Intl.DateTimeFormat("en-IN", {
        timeZone: "Asia/Kolkata", year: "numeric", month: "short", day: "2-digit",
        hour: "2-digit", minute: "2-digit", hour12: false
      }).format(d) + " IST";
    } catch (e) { return d.toISOString(); }
  }

  function ageText(sec) {
    if (sec == null || sec === "") return "age unknown";
    var n = Number(sec);
    if (!isFinite(n) || n < 0) return "age unknown";
    if (n < 90) return Math.round(n) + "s old";
    if (n < 5400) return Math.round(n / 60) + "m old";
    if (n < 172800) return (n / 3600).toFixed(1) + "h old";
    return Math.round(n / 86400) + "d old";
  }

  function num(value, digits) {
    if (value == null || value === "") return "—";
    var n = Number(value);
    if (!isFinite(n)) return "—";
    return n.toLocaleString("en-IN", {
      minimumFractionDigits: digits == null ? 2 : digits,
      maximumFractionDigits: digits == null ? 2 : digits
    });
  }

  function pct(value) {
    if (value == null || value === "") return "—";
    var n = Number(value);
    if (!isFinite(n)) return "—";
    return (n >= 0 ? "+" : "") + n.toFixed(2) + "%";
  }

  function knownStatus(status) {
    return ["fresh", "delayed", "closed", "stale", "unavailable", "invalid",
            "unverified", "unknown", "pre-open", "open", "holiday", "weekend",
            "trading_day", "within_tolerance", "outside_tolerance", "not_comparable",
            "verified", "local", "paper"].indexOf(status) >= 0 ? status : "unknown";
  }

  function chip(status, label) {
    var s = knownStatus(String(status || "unknown").toLowerCase());
    return '<span class="chip ' + esc(s) + '">' + esc(label || String(status || "unknown").toUpperCase()) + "</span>";
  }

  function download(filename, text, mime) {
    try {
      var blob = new Blob([text], { type: (mime || "text/plain") + ";charset=utf-8" });
      var url = URL.createObjectURL(blob);
      var a = document.createElement("a");
      a.href = url;
      a.download = filename;
      a.rel = "noopener";
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(function () { URL.revokeObjectURL(url); }, 2000);
      return true;
    } catch (e) {
      return false;
    }
  }

  function fileText(file, maxBytes) {
    return new Promise(function (resolve, reject) {
      if (!file) return reject(new Error("No file selected."));
      var limit = maxBytes || 2 * 1024 * 1024;
      if (file.size > limit) {
        return reject(new Error("File is too large (" + Math.round(file.size / 1024) +
          " KB). The limit is " + Math.round(limit / 1024) + " KB."));
      }
      var r = new FileReader();
      r.onerror = function () { reject(new Error("Could not read that file.")); };
      r.onload = function () { resolve(String(r.result || "")); };
      r.readAsText(file);
    });
  }

  // ---------- CSV: RFC 4180 parser + formula-injection-safe writer ----------

  function looksNumeric(s) {
    return /^[+-]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][+-]?\d+)?%?$/.test(s);
  }

  function csvCell(value) {
    if (value == null) return "";
    var s = String(value);
    var lead = s.replace(/^\s+/, "");
    // A cell that a spreadsheet could evaluate as a formula is prefixed with
    // an apostrophe. Plain negative numbers stay numbers.
    if (/^[\t\r]/.test(s) || /^[=@]/.test(lead) ||
        (/^[+-]/.test(lead) && !looksNumeric(lead))) {
      s = "'" + s;
    }
    if (/[",\n\r]/.test(s)) s = '"' + s.replace(/"/g, '""') + '"';
    return s;
  }

  function toCsv(columns, rows) {
    var head = columns.map(function (c) { return csvCell(c.label || c.key); }).join(",");
    var body = (rows || []).map(function (row) {
      return columns.map(function (c) {
        var v = typeof c.value === "function" ? c.value(row) : row[c.key];
        return csvCell(v);
      }).join(",");
    });
    return [head].concat(body).join("\r\n") + "\r\n";
  }

  function parseCsv(text) {
    var rows = [], row = [], cell = "", quoted = false, i = 0;
    text = String(text == null ? "" : text).replace(/^\uFEFF/, "");
    while (i < text.length) {
      var ch = text[i];
      if (quoted) {
        if (ch === '"') {
          if (text[i + 1] === '"') { cell += '"'; i += 2; continue; }
          quoted = false; i++; continue;
        }
        cell += ch; i++; continue;
      }
      if (ch === '"') { quoted = true; i++; continue; }
      if (ch === ",") { row.push(cell); cell = ""; i++; continue; }
      if (ch === "\r") { i++; continue; }
      if (ch === "\n") { row.push(cell); rows.push(row); row = []; cell = ""; i++; continue; }
      cell += ch; i++;
    }
    if (quoted) throw new Error("CSV has an unclosed quoted field.");
    if (cell.length || row.length) { row.push(cell); rows.push(row); }
    return rows.filter(function (r) { return r.some(function (x) { return String(x).trim() !== ""; }); });
  }

  // ---------- safe import/export envelopes ----------

  function envelope(kind, data, meta) {
    return {
      schema: "bml." + kind + "/1",
      version: 1,
      app: "Bharat Market Lab",
      kind: kind,
      exported_at: isoNow(),
      paper_only: true,
      meta: meta || {},
      data: data
    };
  }

  function clean(value, depth) {
    depth = depth || 0;
    if (depth > 8) return null;
    if (value == null || typeof value === "number" || typeof value === "boolean") return value;
    if (typeof value === "string") return value.slice(0, 20000);
    if (Array.isArray(value)) return value.slice(0, 5000).map(function (v) { return clean(v, depth + 1); });
    if (typeof value === "object") {
      var out = {};
      Object.keys(value).slice(0, 200).forEach(function (k) {
        if (k === "__proto__" || k === "constructor" || k === "prototype") return;
        out[k] = clean(value[k], depth + 1);
      });
      return out;
    }
    return null;
  }

  function uniqueBy(list, keyFn) {
    var seen = {}, out = [];
    (Array.isArray(list) ? list : []).forEach(function (item, i) {
      var key;
      try { key = String(keyFn ? keyFn(item, i) : item); } catch (e) { key = String(item); }
      if (Object.prototype.hasOwnProperty.call(seen, key)) return;
      seen[key] = true;
      out.push(item);
    });
    return out;
  }

  function parseEnvelope(text, kind) {
    var obj;
    try { obj = JSON.parse(text); } catch (e) {
      return { ok: false, error: "That file is not valid JSON." };
    }
    if (!obj || typeof obj !== "object" || Array.isArray(obj)) {
      return { ok: false, error: "The import must be a JSON object." };
    }
    if (obj.schema !== "bml." + kind + "/1") {
      return { ok: false, error: "Unrecognised file. Expected schema " + ("bml." + kind + "/1") + "." };
    }
    if (Number(obj.version) !== 1) {
      return { ok: false, error: "Unsupported version: " + esc(obj.version) + "." };
    }
    if (!("data" in obj)) return { ok: false, error: "The file has no data field." };
    return { ok: true, data: clean(obj.data), meta: clean(obj.meta || {}) };
  }

  function safeName(value, fallback) {
    var s = String(value == null ? "" : value).replace(/[^A-Za-z0-9._-]+/g, "-").replace(/^-+|-+$/g, "");
    return (s || fallback || "bharat-market-lab").slice(0, 80);
  }

  function stampForFile() {
    var d = new Date();
    function p(n) { return String(n).padStart(2, "0"); }
    return d.getUTCFullYear() + p(d.getUTCMonth() + 1) + p(d.getUTCDate()) + "-" +
      p(d.getUTCHours()) + p(d.getUTCMinutes());
  }

  global.BML = {
    readJSON: readJSON,
    writeJSON: writeJSON,
    remove: removeRaw,
    storageInfo: storageInfo,
    esc: esc,
    uid: uid,
    isoNow: isoNow,
    istStamp: istStamp,
    ageText: ageText,
    num: num,
    pct: pct,
    chip: chip,
    download: download,
    fileText: fileText,
    csvCell: csvCell,
    toCsv: toCsv,
    parseCsv: parseCsv,
    envelope: envelope,
    parseEnvelope: parseEnvelope,
    safeName: safeName,
    stampForFile: stampForFile,
    clean: clean,
    uniqueBy: uniqueBy
  };
})(window);
