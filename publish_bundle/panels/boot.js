/* Run a panel module registered by /panels/<name>.js against real document.
 * External script keeps standalone pages CSP-friendly (no unsafe-eval). */
(function () {
  var sc = document.currentScript;
  var name = sc && sc.getAttribute("data-panel");
  if (!name) return;
  var fn = window.BML_PANELS && window.BML_PANELS[name];
  if (typeof fn === "function") fn(document);
})();
