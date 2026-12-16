/* Node test suite for web/bml_local.js — storage, CSV safety, envelopes. */
import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import vm from "node:vm";

const SRC = fs.readFileSync(new URL("../../web/bml_local.js", import.meta.url), "utf8");

class FakeFileReader {
  readAsText(file) {
    this.result = file && file._text;
    if (this.onload) this.onload();
  }
}

function storage(initial) {
  const map = new Map(initial ? Object.entries(initial) : []);
  return {
    map,
    getItem(k) { return map.has(k) ? map.get(k) : null; },
    setItem(k, v) { map.set(k, String(v)); },
    removeItem(k) { map.delete(k); }
  };
}

function plain(value) { return JSON.parse(JSON.stringify(value)); }

function load(opts = {}) {
  const local = opts.local || storage();
  const session = opts.session || storage();
  const window = { localStorage: local, sessionStorage: session };
  const context = vm.createContext({
    window, console, Intl, Date, Math, JSON, String, Number, Object, Array,
    RegExp, Promise, isFinite, setTimeout, URL, Blob: class {}, FileReader: FakeFileReader
  });
  vm.runInContext(SRC, context);
  return { BML: window.BML, local, session, context };
}

// ---------- storage ----------

test("writes and reads JSON through localStorage", () => {
  const { BML, local } = load();
  assert.equal(BML.storageInfo().mode, "local");
  assert.equal(BML.writeJSON("bml_test", { a: 1, b: [1, 2] }), true);
  assert.deepEqual(plain(BML.readJSON("bml_test", null)), { a: 1, b: [1, 2] });
  assert.ok(local.map.has("bml_test"));
  BML.remove("bml_test");
  assert.equal(BML.readJSON("bml_test", "fallback"), "fallback");
});

test("invalid stored JSON returns the fallback instead of throwing", () => {
  const { BML } = load({ local: storage({ bml_bad: "{not json" }) });
  assert.equal(BML.readJSON("bml_bad", "fallback"), "fallback");
});

test("falls back to sessionStorage when localStorage throws", () => {
  const broken = { getItem() { throw new Error("blocked"); }, setItem() { throw new Error("blocked"); }, removeItem() {} };
  const session = storage();
  const { BML } = load({ local: broken, session });
  assert.equal(BML.storageInfo().mode, "session");
  assert.equal(BML.writeJSON("k", { v: 1 }), true);
  assert.deepEqual(plain(BML.readJSON("k", null)), { v: 1 });
});

test("falls back to memory when both storages fail", () => {
  const broken = { getItem() { throw new Error("blocked"); }, setItem() { throw new Error("blocked"); }, removeItem() { throw new Error("blocked"); } };
  const { BML } = load({ local: broken, session: broken });
  assert.equal(BML.storageInfo().mode, "none");
  assert.equal(BML.writeJSON("k", { v: 2 }), true);
  assert.deepEqual(plain(BML.readJSON("k", null)), { v: 2 });
});

test("quota failure during write keeps the value in memory for this tab", () => {
  const failing = {
    getItem() { return null; },
    setItem(k) {
      if (k === "__bml_probe__") return;
      throw new Error("quota");
    },
    removeItem() {}
  };
  const { BML } = load({ local: failing });
  assert.equal(BML.writeJSON("k", { v: 3 }), false);
  assert.equal(BML.storageInfo().mode, "none");
  assert.deepEqual(plain(BML.readJSON("k", null)), { v: 3 });
});

// ---------- text helpers ----------

test("escapes every HTML-significant character", () => {
  const { BML } = load();
  assert.equal(BML.esc('<img src=x onerror="alert(1)">'),
    "&lt;img src=x onerror=&quot;alert(1)&quot;&gt;");
  assert.equal(BML.esc("A&B's"), "A&amp;B&#39;s");
  assert.equal(BML.esc(null), "");
});

test("formats null and empty values as unavailable, never zero", () => {
  const { BML } = load();
  assert.equal(BML.num(null), "—");
  assert.equal(BML.num(""), "—");
  assert.equal(BML.pct(null), "—");
  assert.equal(BML.pct(undefined), "—");
  assert.equal(BML.ageText(null), "age unknown");
  assert.equal(BML.ageText(""), "age unknown");
  assert.equal(BML.pct(1.234), "+1.23%");
  assert.equal(BML.pct(-0.5), "-0.50%");
});

test("chip labels use a known status class or unknown", () => {
  const { BML } = load();
  assert.equal(BML.chip("stale"), '<span class="chip stale">STALE</span>');
  assert.equal(BML.chip("something", "CUSTOM"), '<span class="chip unknown">CUSTOM</span>');
});

test("safeName removes path characters and falls back", () => {
  const { BML } = load();
  assert.equal(BML.safeName("My List / Q3", "list"), "My-List-Q3");
  assert.equal(BML.safeName("??", "list"), "list");
  assert.equal(BML.safeName("नमस्ते", "list"), "list");
});

// ---------- CSV ----------

test("neutralises spreadsheet formula prefixes but keeps numbers numeric", () => {
  const { BML } = load();
  for (const value of ["=SUM(A1:A9)", "@cmd", "+cmd|' /C calc'!A0", "\tcmd", "\rcmd", "  =1+1"]) {
    const parsed = BML.parseCsv(BML.csvCell(value));
    assert.ok(parsed[0][0].startsWith("'"), `not neutralised: ${JSON.stringify(value)}`);
  }
  for (const value of ["-42", "+3.5", "-0.25%", "1e3", "1234.50", ""]) {
    assert.ok(!BML.csvCell(value).startsWith("'"), `wrongly quoted: ${value}`);
  }
});

test("quotes cells containing separators and quotes", () => {
  const { BML } = load();
  assert.equal(BML.csvCell("a,b"), '"a,b"');
  assert.equal(BML.csvCell('he said "hi"'), '"he said ""hi"""');
  assert.equal(BML.csvCell("line1\nline2"), '"line1\nline2"');
  assert.equal(BML.csvCell(null), "");
});

test("round-trips unicode, commas, quotes and newlines", () => {
  const { BML } = load();
  const rows = [{
    a: "₹1,23,456.78", b: "नमस्ते\nदुनिया", c: 'line "quoted"', d: "plain"
  }];
  const columns = [
    { key: "a", label: "A" }, { key: "b", label: "B" },
    { key: "c", label: "C" }, { key: "d", label: "D" }
  ];
  const csv = BML.toCsv(columns, rows);
  const parsed = plain(BML.parseCsv(csv));
  assert.equal(parsed.length, 2);
  assert.deepEqual(parsed[0], ["A", "B", "C", "D"]);
  assert.deepEqual(parsed[1], [rows[0].a, rows[0].b, rows[0].c, rows[0].d]);
});

test("parses BOM, CRLF, escaped quotes and blank lines", () => {
  const { BML } = load();
  const rows = plain(BML.parseCsv('\uFEFFa,b\r\n"x ""y""",2\r\n\r\n'));
  assert.deepEqual(rows, [["a", "b"], ['x "y"', "2"]]);
});

test("rejects an unclosed quoted field", () => {
  const { BML } = load();
  assert.throws(() => BML.parseCsv('a,"b'), /unclosed/i);
});

test("uniqueBy keeps the first duplicate", () => {
  const { BML } = load();
  const rows = [{ id: "a", n: 1 }, { id: "b", n: 2 }, { id: "a", n: 3 }];
  assert.deepEqual(plain(BML.uniqueBy(rows, (r) => r.id)), [{ id: "a", n: 1 }, { id: "b", n: 2 }]);
});

// ---------- envelopes and file limits ----------

test("envelope round-trips and records the schema", () => {
  const { BML } = load();
  const env = BML.envelope("journal", { entries: [] }, { storage_mode: "local" });
  assert.equal(env.schema, "bml.journal/1");
  assert.equal(env.version, 1);
  assert.equal(env.paper_only, true);
  const parsed = BML.parseEnvelope(JSON.stringify(env), "journal");
  assert.equal(parsed.ok, true);
  assert.deepEqual(plain(parsed.data), { entries: [] });
});

test("rejects wrong kind, unsupported version, missing data and non-object JSON", () => {
  const { BML } = load();
  const base = BML.envelope("journal", { entries: [] });
  assert.equal(BML.parseEnvelope(JSON.stringify({ ...base, schema: "bml.watchlists/1" }), "journal").ok, false);
  assert.equal(BML.parseEnvelope(JSON.stringify({ ...base, version: 2 }), "journal").ok, false);
  const noData = { ...base };
  delete noData.data;
  assert.equal(BML.parseEnvelope(JSON.stringify(noData), "journal").ok, false);
  assert.equal(BML.parseEnvelope("[]", "journal").ok, false);
  assert.equal(BML.parseEnvelope("{oops", "journal").ok, false);
});

test("clean removes prototype keys, caps arrays and depth", () => {
  const { BML } = load();
  const dirty = JSON.parse('{"__proto__":{"polluted":true},"constructor":{"x":1},"safe":"ok"}');
  const cleaned = plain(BML.clean(dirty));
  assert.equal(Object.prototype.hasOwnProperty.call(cleaned, "__proto__"), false);
  assert.equal(Object.prototype.hasOwnProperty.call(cleaned, "constructor"), false);
  assert.equal(cleaned.safe, "ok");
  assert.equal(BML.clean(new Array(6000).fill(1)).length, 5000);
  let deep = { v: "end" };
  for (let i = 0; i < 12; i++) deep = { child: deep };
  const bounded = BML.clean(deep);
  let cursor = bounded, steps = 0;
  while (cursor && cursor.child) { cursor = cursor.child; steps++; }
  assert.ok(steps <= 8, `depth not bounded: ${steps}`);
});

test("fileText rejects oversized files before reading", async () => {
  const { BML } = load();
  await assert.rejects(BML.fileText({ size: 2049 }, 2048), /too large/i);
});

test("fileText reads a normal file", async () => {
  const { BML } = load();
  const text = await BML.fileText({ size: 5, _text: "hello" }, 2048);
  assert.equal(text, "hello");
});
