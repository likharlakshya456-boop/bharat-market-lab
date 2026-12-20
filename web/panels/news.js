/* Bharat Market Lab — news panel module (shared by standalone /news.html
 * and embedded /terminal.html shadow root without unsafe-eval). */
window.BML_PANELS = window.BML_PANELS || {};
window.BML_PANELS["news"] = function (document) {
(function () {
  var state = { data: null, filter: "All", q: "" };
  var FILTERS = ["All", "Positive", "Negative", "Neutral"];

  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }
  function tone(s) { return s === "positive" ? "pos" : s === "negative" ? "neg" : "neu"; }
  function ago(iso) {
    if (!iso) return "";
    var t = new Date(iso); if (isNaN(t)) return "";
    var m = Math.max(0, Math.round((Date.now() - t.getTime()) / 60000));
    if (m < 1) return "just now";
    if (m < 60) return m + "m ago";
    var h = Math.round(m / 60);
    if (h < 24) return h + "h ago";
    return Math.round(h / 24) + "d ago";
  }
  function stamp(d) {
    if (!d || !d.as_of) return "…";
    var t = new Date(d.as_of * 1000);
    function p(n) { return String(n).padStart(2, "0"); }
    return "as of " + p(t.getHours()) + ":" + p(t.getMinutes()) + ":" + p(t.getSeconds()) + " IST";
  }

  function chip(e) {
    var k = e.kind === "stock" ? "STK" : e.kind === "sector" ? "SEC" : e.kind === "macro" ? "MAC" : "MKT";
    var cls = tone(e.direction) + (e.kind === "macro" ? " macro" : "");
    var label = e.symbol ? e.symbol + " · " + e.name : e.name;
    return '<span class="np-chip ' + cls + '"><span class="k">' + k + '</span>' + esc(label) + '</span>';
  }

  function renderHero(s) {
    s = s || {};
    var india = s.india || {};
    document.getElementById("np-stats").innerHTML =
      '<div class="np-stat pos"><b>' + (s.positive || 0) + '</b><span>Positive</span></div>' +
      '<div class="np-stat neg"><b>' + (s.negative || 0) + '</b><span>Negative</span></div>' +
      '<div class="np-stat neu"><b>' + (s.neutral || 0) + '</b><span>Neutral</span></div>' +
      '<div class="np-stat ' + (s.net >= 8 ? "pos" : s.net <= -8 ? "neg" : "neu") + '"><b>' + (s.net > 0 ? "+" : "") + (s.net || 0) + '</b><span>Net tone</span></div>';
    document.getElementById("np-india").innerHTML =
      '<div class="k">India impact</div>' +
      '<div class="v ' + tone((india.label || "").toLowerCase().indexOf("negative") >= 0 ? "negative" : (india.label || "").toLowerCase().indexOf("positive") >= 0 ? "positive" : "neutral") + '">' + esc(india.label || "—") + '</div>' +
      '<div class="n">' + (india.positive || 0) + ' positive · ' + (india.negative || 0) + ' negative · ' + (india.neutral || 0) + ' neutral after macro adjustment</div>';
  }

  function renderSectors(list) {
    var el = document.getElementById("np-sectors");
    if (!list || !list.length) { el.innerHTML = '<span class="np-empty">No sector signal yet.</span>'; return; }
    el.innerHTML = list.map(function (s) {
      var cls = s.net > 0 ? "pos" : s.net < 0 ? "neg" : "";
      return '<span class="np-sec ' + cls + '">' + esc(s.name) + ' ' + (s.net > 0 ? "+" : "") + s.net + '</span>';
    }).join("");
  }

  function renderTabs() {
    var el = document.getElementById("np-tabs");
    el.innerHTML = FILTERS.map(function (f) {
      return '<button type="button" class="np-tab' + (f === state.filter ? " on" : "") + '" data-f="' + f + '">' + f + '</button>';
    }).join("");
    Array.prototype.forEach.call(el.querySelectorAll(".np-tab"), function (b) {
      b.addEventListener("click", function () { state.filter = b.getAttribute("data-f"); renderTabs(); renderFeed(); });
    });
  }

  function renderFeed() {
    var items = (state.data && state.data.items) || [];
    var host = document.getElementById("np-feed");
    var want = state.filter.toLowerCase();
    var rows = items.filter(function (r) { return want === "all" || r.sentiment === want; });
    if (!rows.length) { host.innerHTML = '<div class="np-empty">No headlines in this filter.</div>'; return; }
    host.innerHTML = rows.map(function (r) {
      var cls = tone(r.sentiment);
      var chips = (r.for || []).slice(0, 6).map(chip).join("");
      var why = (r.reasons || []).length ? '<div class="np-why"><b>Matched:</b> ' + esc(r.reasons.join(", ")) + '</div>' : "";
      var indiaLine = "";
      if (r.india && r.india !== r.sentiment && r.india !== "neutral") {
        indiaLine = '<div class="np-india-line">India impact: <b class="' + tone(r.india) + '">' +
          (r.india === "negative" ? "negative ↓" : "positive ↑") +
          '</b> — the macro driver cuts against the headline.</div>';
      }
      var tag = r.tag && r.tag !== "NEWS" ? '<span class="tag">' + esc(r.tag) + '</span> · ' : "";
      return '<article class="np-item ' + cls + '">' +
        '<span class="np-badge ' + cls + '">' + r.sentiment.slice(0, 3).toUpperCase() + '</span>' +
        '<div class="np-main">' +
          '<a class="np-title" href="' + esc(r.link) + '" target="_blank" rel="noopener noreferrer">' + esc(r.title) + '</a>' +
          '<div class="np-meta">' + ago(r.time) + (r.source ? ' · ' + esc(r.source) : '') + (tag ? ' · ' + tag : '') + '</div>' +
          '<div class="np-tags">' + chips + '</div>' + why + indiaLine +
        '</div></article>';
    }).join("");
  }

  async function load(force) {
    var btn = document.getElementById("np-refresh");
    btn.classList.add("busy"); btn.textContent = "Scoring…";
    try {
      var url = "/api/news/analysis";
      var params = [];
      if (state.q) params.push("q=" + encodeURIComponent(state.q));
      else if (force) params.push("refresh=1");
      if (params.length) url += "?" + params.join("&");
      var r = await fetch(url, { cache: "no-store" });
      var d = await r.json();
      if (!d || d.error) throw new Error((d && d.error) || "bad response");
      state.data = d;
      renderHero(d.summary);
      renderSectors((d.summary || {}).sectors);
      renderTabs(); renderFeed();
      document.getElementById("np-asof").textContent = stamp(d) + (state.q ? " · " + state.q : "");
    } catch (e) {
      document.getElementById("np-asof").textContent = "offline — retrying";
      document.getElementById("np-feed").innerHTML = '<div class="np-empty">Could not reach /api/news/analysis: ' + esc(e.message) + '</div>';
    }
    btn.classList.remove("busy"); btn.textContent = "Refresh";
  }

  function runSearch() {
    state.q = document.getElementById("np-q").value.trim();
    state.filter = "All";
    load(true);
  }
  document.getElementById("np-refresh").addEventListener("click", function () { load(true); });
  document.getElementById("np-go").addEventListener("click", runSearch);
  document.getElementById("np-clear").addEventListener("click", function () {
    document.getElementById("np-q").value = ""; state.q = ""; state.filter = "All"; load(true);
  });
  document.getElementById("np-q").addEventListener("keydown", function (e) { if (e.key === "Enter") runSearch(); });

  renderTabs();
  load(false);
  setInterval(function () { load(false); }, 120000);
})();
};
