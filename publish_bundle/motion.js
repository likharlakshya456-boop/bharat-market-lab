/* Bharat Market Lab — shared motion runtime.
   Calm, purposeful motion only:
   - scroll progress bar
   - soft fade + slight lift reveals (.rv)
   - lazy-image pre-warming
   - restrained single-line hero contour (if #hero-canvas exists)
   - brief value flash helper (bmlFlash) when live data genuinely changes
   No number-counting gimmicks, no parallax tilt, no drifting fake candles.
   All effects respect prefers-reduced-motion. */
(function () {
  "use strict";
  var reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  if (!reduced) document.documentElement.classList.add("bml-motion");

  function onReady(fn) {
    if (document.readyState !== "loading") fn();
    else document.addEventListener("DOMContentLoaded", fn);
  }

  onReady(function () {
    /* scroll progress bar */
    var bar = document.getElementById("scrollbar-progress");
    if (!bar && !reduced) {
      bar = document.createElement("div");
      bar.id = "scrollbar-progress";
      document.body.appendChild(bar);
    }
    function progress() {
      if (!bar) return;
      var h = document.documentElement;
      var max = h.scrollHeight - h.clientHeight;
      bar.style.width = (max > 0 ? (h.scrollTop / max) * 100 : 0) + "%";
    }
    if (bar) { window.addEventListener("scroll", progress, { passive: true }); progress(); }

    /* reveal on scroll — generous rootMargin so fast scrolls never catch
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

    /* wake lazy images well before they scroll into view */
    var lazyImgs = document.querySelectorAll('img[loading="lazy"]');
    if (("IntersectionObserver" in window) && lazyImgs.length) {
      var iio = new IntersectionObserver(function (entries) {
        entries.forEach(function (en) {
          if (en.isIntersecting) { en.target.loading = "eager"; iio.unobserve(en.target); }
        });
      }, { rootMargin: "600px 0px 600px 0px" });
      lazyImgs.forEach(function (img) { iio.observe(img); });
    }

    /* subtle static architectural contour behind subpage heroes (no drifting candles) */
    var canvas = document.getElementById("hero-canvas");
    var saveData = !!(navigator.connection && navigator.connection.saveData);
    if (canvas && !saveData) {
      var ctx = canvas.getContext("2d");
      function drawQuietContour() {
        var r = canvas.parentElement.getBoundingClientRect();
        var W = canvas.width = Math.max(320, Math.round(r.width));
        var H = canvas.height = Math.max(220, Math.round(r.height));
        ctx.clearRect(0, 0, W, H);
        /* faint research grid */
        ctx.strokeStyle = "rgba(11, 77, 56, .045)";
        ctx.lineWidth = 1;
        for (var gy = 48; gy < H; gy += 48) {
          ctx.beginPath(); ctx.moveTo(0, gy); ctx.lineTo(W, gy); ctx.stroke();
        }
        /* one quiet decorative curve */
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

  /* brief flash helper for live pages when a real value changes: bmlFlash(el, +1|-1) */
  window.bmlFlash = function (el, dir) {
    if (!el || reduced) return;
    el.classList.remove("flash-up", "flash-down");
    void el.offsetWidth;
    el.classList.add(dir >= 0 ? "flash-up" : "flash-down");
  };
})();
