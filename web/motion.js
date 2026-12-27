/* Bharat Market Lab — shared motion runtime.
   Calm, purposeful motion only:
   - Live MotionState (reduced-motion listener + persisted Calm mode + saveData)
   - Compositor-only scroll progress bar (transform: scaleX)
   - Soft reveal (.rv) with IntersectionObserver fallback + scroll sweep
   - Lazy-image pre-warming
   - Throttled honest tick flash (bmlFlash, <=2.8 flashes/s per cell, WCAG 2.3.1)
   - Smooth sparkline path morpher (morphPolyline) & user-initiated FLIP helper
   No number-counting gimmicks, no parallax tilt, no drifting fake candles. */
(function () {
  "use strict";
  var CALM_KEY = "bml-calm";
  var mq = window.matchMedia ? window.matchMedia("(prefers-reduced-motion: reduce)") : { matches: false };
  var saveData = !!(navigator.connection && navigator.connection.saveData);

  function readCalm() {
    try { return localStorage.getItem(CALM_KEY) === "1"; } catch (_) { return false; }
  }

  var state = {
    reduced: !!mq.matches,
    calm: readCalm(),
    saveData: saveData,
    listeners: []
  };

  function shouldMove() { return !state.reduced && !state.calm && !state.saveData; }
  function shouldAnimateData() { return !state.reduced && !state.calm; }

  function syncDom() {
    var root = document.documentElement;
    root.classList.toggle("bml-motion", !state.reduced);
    root.classList.toggle("bml-calm", state.calm || state.reduced);
    var btns = document.querySelectorAll("[data-calm-toggle]");
    for (var i = 0; i < btns.length; i++) {
      var on = state.calm;
      btns[i].setAttribute("aria-pressed", on ? "true" : "false");
      var lbl = btns[i].querySelector(".calm-val");
      if (lbl) lbl.textContent = on ? "on" : "off";
      else btns[i].textContent = "Calm: " + (on ? "on" : "off");
    }
    state.listeners.forEach(function (fn) { try { fn(state); } catch (_) {} });
  }

  syncDom();

  if (mq && typeof mq.addEventListener === "function") {
    mq.addEventListener("change", function (e) {
      state.reduced = !!e.matches;
      syncDom();
    });
  } else if (mq && typeof mq.addListener === "function") {
    mq.addListener(function (e) {
      state.reduced = !!e.matches;
      syncDom();
    });
  }

  function setCalm(on) {
    state.calm = !!on;
    try { localStorage.setItem(CALM_KEY, state.calm ? "1" : "0"); } catch (_) {}
    syncDom();
  }

  /* Resample an array of numbers to target length N using linear interpolation */
  function resample(arr, n) {
    if (!arr || !arr.length) return [];
    if (arr.length === 1) return Array(n).fill(arr[0]);
    if (arr.length === n) return arr.slice();
    var out = new Array(n);
    var last = arr.length - 1;
    for (var i = 0; i < n; i++) {
      var pos = (i / (n - 1)) * last;
      var lo = Math.floor(pos);
      var hi = Math.min(last, lo + 1);
      var t = pos - lo;
      out[i] = arr[lo] + (arr[hi] - arr[lo]) * t;
    }
    return out;
  }

  function toPointsStr(vals, w, h) {
    var mn = Math.min.apply(null, vals);
    var mx = Math.max.apply(null, vals);
    var rng = (mx - mn) || 1;
    var n = vals.length;
    return vals.map(function (v, i) {
      var x = n > 1 ? (i / (n - 1)) * w : w / 2;
      var y = h - 3 - ((v - mn) / rng) * (h - 6);
      return x.toFixed(1) + "," + y.toFixed(1);
    }).join(" ");
  }

  /* Smoothly morph a sparkline <polyline> + optional <polygon> area over ~220ms */
  var morphTimers = new WeakMap();
  function morphPolyline(poly, area, nextVals, w, h) {
    if (!poly || !nextVals || nextVals.length < 2) return;
    w = w || 84; h = h || 26;
    var prev = poly._bmlVals;
    var ptsNow = toPointsStr(nextVals, w, h);
    if (!prev || prev.length < 2 || !shouldAnimateData()) {
      poly.setAttribute("points", ptsNow);
      if (area) area.setAttribute("points", "0," + h + " " + ptsNow + " " + w + "," + h);
      poly._bmlVals = nextVals.slice();
      return;
    }
    var n = Math.max(prev.length, nextVals.length, 16);
    var from = resample(prev, n);
    var to = resample(nextVals, n);
    var prevRaf = morphTimers.get(poly);
    if (prevRaf) cancelAnimationFrame(prevRaf);
    var t0 = performance.now();
    var dur = 220;
    function step(now) {
      var p = Math.min(1, (now - t0) / dur);
      var e = 1 - Math.pow(1 - p, 3);
      var cur = new Array(n);
      for (var i = 0; i < n; i++) cur[i] = from[i] + (to[i] - from[i]) * e;
      var s = toPointsStr(cur, w, h);
      poly.setAttribute("points", s);
      if (area) area.setAttribute("points", "0," + h + " " + s + " " + w + "," + h);
      if (p < 1 && shouldAnimateData()) {
        morphTimers.set(poly, requestAnimationFrame(step));
      } else {
        poly._bmlVals = nextVals.slice();
        morphTimers.delete(poly);
      }
    }
    morphTimers.set(poly, requestAnimationFrame(step));
  }

  /* FLIP helper strictly for user-initiated reorder (never for 1s live polling) */
  function flipReorder(container, mutateFn) {
    if (!container || typeof mutateFn !== "function") return;
    if (!shouldMove()) { mutateFn(); return; }
    var items = Array.prototype.slice.call(container.children);
    var first = new Map();
    items.forEach(function (el) { first.set(el, el.getBoundingClientRect()); });
    mutateFn();
    items.forEach(function (el) {
      var before = first.get(el);
      if (!before) return;
      var after = el.getBoundingClientRect();
      var dx = before.left - after.left;
      var dy = before.top - after.top;
      if (Math.abs(dx) > 0.5 || Math.abs(dy) > 0.5) {
        if (typeof el.animate === "function") {
          el.animate(
            [{ transform: "translate(" + dx + "px," + dy + "px)" }, { transform: "none" }],
            { duration: 180, easing: "cubic-bezier(.16, 1, .3, 1)" }
          );
        }
      }
    });
  }

  function haptic() {
    if (!shouldMove()) return;
    try { if (navigator.vibrate) navigator.vibrate(10); } catch (_) {}
  }

  /* Brief throttled flash helper when a real value changes: bmlFlash(el, +1|-1)
     Throttled to >=360ms per element so it can never strobe (>3 flashes/sec, WCAG 2.3.1). */
  var lastFlash = new WeakMap();
  window.bmlFlash = function (el, dir) {
    if (!el || !shouldAnimateData()) return;
    var now = performance.now();
    var prev = lastFlash.get(el) || 0;
    if (now - prev < 360) return;
    lastFlash.set(el, now);
    el.classList.remove("flash-up", "flash-down");
    void el.offsetWidth;
    el.classList.add(dir >= 0 ? "flash-up" : "flash-down");
  };

  window.bmlMotion = {
    shouldMove: shouldMove,
    shouldAnimateData: shouldAnimateData,
    isCalm: function () { return state.calm; },
    setCalm: setCalm,
    toggleCalm: function () { setCalm(!state.calm); },
    subscribe: function (fn) { if (typeof fn === "function") state.listeners.push(fn); },
    morphPolyline: morphPolyline,
    flipReorder: flipReorder,
    haptic: haptic
  };

  function onReady(fn) {
    if (document.readyState !== "loading") fn();
    else document.addEventListener("DOMContentLoaded", fn);
  }

  onReady(function () {
    syncDom();

    /* Delegate clicks on any [data-calm-toggle] button */
    document.addEventListener("click", function (e) {
      var btn = e.target && e.target.closest ? e.target.closest("[data-calm-toggle]") : null;
      if (btn) window.bmlMotion.toggleCalm();
    });

    /* Compositor-only scroll progress bar (transform: scaleX) */
    var bar = document.getElementById("scrollbar-progress");
    if (!bar && !state.reduced) {
      bar = document.createElement("div");
      bar.id = "scrollbar-progress";
      document.body.appendChild(bar);
    }
    function progress() {
      if (!bar || !shouldMove()) { if (bar) bar.style.transform = "scaleX(0)"; return; }
      var h = document.documentElement;
      var max = h.scrollHeight - h.clientHeight;
      var ratio = max > 0 ? Math.min(1, Math.max(0, h.scrollTop / max)) : 0;
      bar.style.transform = "scaleX(" + ratio.toFixed(4) + ")";
    }
    if (bar) { window.addEventListener("scroll", progress, { passive: true }); progress(); }

    /* Reveal on scroll — generous rootMargin so fast scrolls never catch
       a heading or card still at opacity 0 */
    var rvEls = Array.prototype.slice.call(document.querySelectorAll(".rv"));
    if (("IntersectionObserver" in window) && rvEls.length) {
      var io = new IntersectionObserver(function (entries) {
        entries.forEach(function (en) {
          if (en.isIntersecting || en.boundingClientRect.top < 0) {
            en.target.classList.add("in"); io.unobserve(en.target);
          }
        });
      }, { threshold: 0.08, rootMargin: "200px 0px 200px 0px" });
      rvEls.forEach(function (el) { io.observe(el); });

      var sweepQueued = false;
      function sweep() {
        sweepQueued = false;
        var limit = (window.scrollY || window.pageYOffset || 0) + window.innerHeight + 200;
        rvEls.forEach(function (el) {
          if (!el.classList.contains("in") && el.getBoundingClientRect().top < limit) {
            el.classList.add("in"); io.unobserve(el);
          }
        });
      }
      function queueSweep() {
        if (sweepQueued) return;
        sweepQueued = true;
        requestAnimationFrame(sweep);
      }
      window.addEventListener("scroll", queueSweep, { passive: true });
      window.addEventListener("resize", queueSweep);
      queueSweep();
    } else {
      rvEls.forEach(function (el) { el.classList.add("in"); });
    }

    /* Wake lazy images well before they scroll into view */
    var lazyImgs = document.querySelectorAll('img[loading="lazy"]');
    if (("IntersectionObserver" in window) && lazyImgs.length) {
      var iio = new IntersectionObserver(function (entries) {
        entries.forEach(function (en) {
          if (en.isIntersecting) { en.target.loading = "eager"; iio.unobserve(en.target); }
        });
      }, { rootMargin: "600px 0px 600px 0px" });
      lazyImgs.forEach(function (img) { iio.observe(img); });
    }

    /* Subtle static architectural contour behind subpage heroes (no drifting candles) */
    var canvas = document.getElementById("hero-canvas");
    if (canvas && !saveData) {
      var ctx = canvas.getContext("2d");
      function drawQuietContour() {
        var r = canvas.parentElement.getBoundingClientRect();
        var W = canvas.width = Math.max(320, Math.round(r.width));
        var H = canvas.height = Math.max(220, Math.round(r.height));
        ctx.clearRect(0, 0, W, H);
        ctx.strokeStyle = "rgba(11, 77, 56, .045)";
        ctx.lineWidth = 1;
        for (var gy = 48; gy < H; gy += 48) {
          ctx.beginPath(); ctx.moveTo(0, gy); ctx.lineTo(W, gy); ctx.stroke();
        }
        ctx.beginPath();
        for (var i = 0; i <= 60; i++) {
          var x = (i / 60) * W;
          var y = H * (0.72 - 0.16 * (i / 60) + 0.06 * Math.sin(i / 8.5));
          if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
        }
        ctx.strokeStyle = "rgba(11, 77, 56, .16)";
        ctx.lineWidth = 1.5;
        ctx.lineJoin = "round";
        ctx.stroke();
      }
      drawQuietContour();
      window.addEventListener("resize", drawQuietContour);
    }
  });
})();
