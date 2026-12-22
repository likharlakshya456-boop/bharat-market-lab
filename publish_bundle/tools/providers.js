/* Read-only provider comparison: one opt-in sample, no polling. */
(function () {
  "use strict";
  var $ = function (id) { return document.getElementById(id); };
  var state = { data: null, loading: false };

  function statusChip(s) {
    var label = ({
      within_tolerance: "WITHIN TOLERANCE", outside_tolerance: "OUTSIDE TOLERANCE",
      not_comparable: "NOT COMPARABLE", sampled: "SAMPLED", unavailable: "UNAVAILABLE",
      not_loaded: "NOT LOADED"
    })[s] || String(s || "unknown").toUpperCase();
    return BML.chip(s, label);
  }
  function compact(q) {
    if (!q) return '<span class="muted">No sample</span>';
    var bits = [];
    bits.push('<b>' + BML.esc(q.provider || q.source || "provider") + "</b>");
    bits.push(q.ltp == null ? "—" : "₹" + BML.num(q.ltp));
    bits.push(q.pct == null ? "—" : BML.pct(q.pct));
    var sub = [];
    if (q.status) sub.push(q.status);
    if (q.session) sub.push(q.session);
    if (q.source_time) sub.push("src " + BML.istStamp(q.source_time));
    else if (q.freshness_basis === "fetch_time_only") sub.push("fetch-time only");
    if (q.age_sec != null) sub.push(BML.ageText(q.age_sec));
    return '<div>' + bits.join(" · ") + '</div><div class="meta">' + BML.esc(sub.join(" · ")) + "</div>" +
      (q.quality && q.quality.length ? '<div class="meta">flags: ' + BML.esc(q.quality.join(", ")) + "</div>" : "");
  }
  function why(c) {
    var bits = [];
    if (c.not_comparable_reason) bits.push(c.not_comparable_reason);
    (c.warnings || []).forEach(function (w) { bits.push(w); });
    if (c.timestamp_delta_sec != null) bits.push("fetch Δ " + c.timestamp_delta_sec + "s (window " + c.alignment_window_sec + "s)");
    return bits.length ? bits.join(" · ") : "—";
  }

  function renderTolerances(t) {
    if (!t) return;
    var html = '<dl class="kv">';
    Object.keys(t).forEach(function (k) {
      var row = t[k] || {};
      html += "<dt>" + BML.esc(k) + "</dt><dd>" + BML.esc(row.label || "") +
        '<div class="meta mono">absolute floor ' + BML.esc(row.abs_floor) + " · relative " +
        BML.esc(row.rel_pct) + "% · pct-point " + BML.esc(row.pct_points) + "</div></dd>";
    });
    html += "</dl>";
    $("pc-tolerances").innerHTML = html;
  }

  function renderSummary(d) {
    var rows = d.comparisons || [];
    var counts = { within_tolerance: 0, outside_tolerance: 0, not_comparable: 0, other: 0 };
    rows.forEach(function (r) {
      if (counts[r.status] != null) counts[r.status]++;
      else counts.other++;
    });
    var html = '<div class="tstat-grid">' +
      '<div class="tstat good"><b>' + counts.within_tolerance + "</b><span>Within tolerance</span></div>" +
      '<div class="tstat warn"><b>' + counts.outside_tolerance + "</b><span>Outside tolerance</span></div>" +
      '<div class="tstat"><b>' + counts.not_comparable + "</b><span>Not comparable</span></div>" +
      '<div class="tstat"><b>' + (d.provider_calls == null ? "—" : d.provider_calls) + "</b><span>Provider calls</span></div>" +
      "</div>" +
      '<dl class="kv" style="margin-top:10px">' +
      "<dt>Sampled at</dt><dd>" + BML.esc(d.as_of_ist || d.as_of || "—") + "</dd>" +
      "<dt>Mode</dt><dd>" + BML.esc(d.mode || "—") + "</dd>" +
      "<dt>Alignment window</dt><dd>" + BML.esc(d.alignment_window_sec) + " seconds while open</dd>" +
      "<dt>Stock sample</dt><dd>" + BML.esc(d.stock_sample_note || "—") + "</dd>" +
      "</dl>";
    $("pc-summary").innerHTML = html;
    $("pc-calls").textContent = "provider_calls: " + (d.provider_calls == null ? "unknown" : d.provider_calls);
    renderTolerances(d.tolerances);
    $("pc-banner").className = "tool-banner ok";
    $("pc-banner").innerHTML = "<b>Sample taken from existing snapshots.</b> No provider request was sent by this diagnostic. " +
      BML.esc((d.comparisons || []).length) + " comparison(s) · " +
      BML.esc(d.as_of_ist ? BML.istStamp(d.as_of_ist) : "");
  }

  function renderRows(d) {
    var rows = d.comparisons || [];
    if (!rows.length) {
      $("pc-rows").innerHTML = '<tr><td colspan="8" class="empty">No comparison rows in this sample.</td></tr>';
      return;
    }
    $("pc-rows").innerHTML = rows.map(function (c) {
      var tol = c.tolerance || {};
      return "<tr>" +
        '<td><b>' + BML.esc(c.label || c.kind) + '</b><div class="meta">' + BML.esc(c.kind) + "</div></td>" +
        "<td>" + statusChip(c.status) + "</td>" +
        "<td>" + compact(c.left) + "</td>" +
        "<td>" + compact(c.right) + "</td>" +
        '<td class="num">' + (c.absolute_diff == null ? "—" : BML.num(c.absolute_diff, 4)) +
          (c.absolute_tolerance != null ? '<div class="meta">tol ' + BML.num(c.absolute_tolerance, 4) + "</div>" : "") + "</td>" +
        '<td class="num">' + (c.percent_diff == null ? "—" : BML.num(c.percent_diff, 4) + "%") + "</td>" +
        '<td class="num">' + (c.timestamp_delta_sec == null ? "—" : BML.num(c.timestamp_delta_sec, 1) + "s") + "</td>" +
        '<td class="meta">' + BML.esc(why(c)) + "</td>" +
        "</tr>";
    }).join("");
  }

  function renderOption(d) {
    var o = d.options || {};
    var host = $("pc-option");
    if (!o || o.status === "not_loaded" || o.status === "unavailable") {
      host.innerHTML = '<div class="chips" style="margin-bottom:8px">' + statusChip(o.status || "not_loaded") + "</div>" +
        '<p class="tool-note">' + BML.esc(o.note || "No cached option snapshot is available.") + "</p>";
      return;
    }
    var cmp = o.comparison || {};
    var scope = o.scope || cmp.scope || {};
    var flags = o.flags || cmp.quality_flags || {};
    var flagRows = Object.keys(flags).map(function (k) {
      return "<dt>" + BML.esc(k) + "</dt><dd>" + BML.esc(flags[k]) + "</dd>";
    }).join("");
    var flagBlock = flagRows
      ? '<div style="margin-top:8px"><b style="font-size:10px;letter-spacing:.05em;color:var(--soft)">QUALITY FLAGS</b><dl class="kv">' + flagRows + "</dl></div>"
      : "";
    host.innerHTML = '<div class="tchips" style="margin-bottom:8px">' + statusChip(o.status) +
      (o.expiry ? '<span class="chip">EXPIRY ' + BML.esc(o.expiry) + "</span>" : "") +
      (scope.strike_window ? '<span class="chip">WINDOW ±' + BML.esc(scope.strike_window) + "</span>" : "") +
      "</div>" +
      '<dl class="kv">' +
      "<dt>Comparison</dt><dd>" + statusChip(cmp.status || "not_comparable") + "</dd>" +
      "<dt>Reason</dt><dd>" + BML.esc(cmp.not_comparable_reason || cmp.warnings && cmp.warnings.join(", ") || "—") + "</dd>" +
      "<dt>Snapshot status</dt><dd>" + BML.esc(o.snapshot_status || "—") + "</dd>" +
      "<dt>Spot status</dt><dd>" + BML.esc(o.spot_status || "—") + "</dd>" +
      "<dt>Expiry</dt><dd>" + BML.esc(scope.expiry || o.expiry || "—") + "</dd>" +
      "<dt>Strike rows</dt><dd>" + BML.esc(scope.strike_rows_total == null ? "—" : scope.strike_rows_total) + "</dd>" +
      "<dt>Premiums compared</dt><dd>no — " + BML.esc(scope.premium_scope_reason || "not like-for-like across strikes, sides or expiries") + "</dd>" +
      "</dl>" + flagBlock +
      '<p class="tool-note">' + BML.esc(o.note || "") + "</p>";
  }

  function renderBreakers(d) {
    var list = d.providers || [];
    if (!list.length) {
      $("pc-breakers").innerHTML = '<div class="empty">No provider calls have been recorded by a breaker since server start.</div>';
      return;
    }
    $("pc-breakers").innerHTML = '<ul class="tool-list">' + list.map(function (p) {
      var st = p.state || "closed";
      return '<li style="display:block"><div><b>' + BML.esc(p.provider || "provider") + "</b> " +
        BML.chip(st, String(st).toUpperCase()) +
        (p.retry_after_sec ? ' <span class="mono">retry ' + Math.round(p.retry_after_sec) + "s</span>" : "") + "</div>" +
        '<div class="meta">failures ' + BML.esc(p.failures == null ? 0 : p.failures) +
        " · successes " + BML.esc(p.last_success_at ? BML.istStamp(p.last_success_at) : "none") +
        (p.last_error ? " · last error " + BML.esc(p.last_error) : "") + "</div></li>";
    }).join("") + "</ul>";
  }

  function render(d) {
    state.data = d;
    renderSummary(d);
    renderRows(d);
    renderOption(d);
    renderBreakers(d);
  }

  function sample() {
    if (state.loading) return;
    state.loading = true;
    var btn = $("pc-sample");
    btn.disabled = true;
    btn.textContent = "Sampling…";
    $("pc-banner").className = "tool-banner";
    $("pc-banner").textContent = "Reading the current in-memory snapshots. No provider call is sent.";
    fetch("/api/providers/compare", { cache: "no-store" })
      .then(function (r) { if (!r.ok) throw new Error("HTTP " + r.status); return r.json(); })
      .then(function (d) {
        if (!d || d.error) throw new Error((d && d.error) || "bad response");
        render(d);
      })
      .catch(function (e) {
        $("pc-banner").className = "tool-banner bad";
        $("pc-banner").textContent = "Sample failed: " + e.message + ". No comparison is guessed.";
      })
      .then(function () {
        state.loading = false;
        btn.disabled = false;
        btn.textContent = "Take another sample";
      });
  }

  $("pc-sample").addEventListener("click", sample);
})();
