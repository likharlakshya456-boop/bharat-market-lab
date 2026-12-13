/* Bharat Market Lab — shared motion runtime.
   - page entrance, scroll progress, reveal-on-scroll, animated counters,
     hero canvas chart, parallax collage tilt, number flash helper.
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

    /* reveal on scroll */
    var rvEls = document.querySelectorAll(".rv");
    if (("IntersectionObserver" in window) && rvEls.length) {
      var io = new IntersectionObserver(function (entries) {
        entries.forEach(function (en) {
          if (en.isIntersecting) { en.target.classList.add("in"); io.unobserve(en.target); }
        });
      }, { threshold: 0.12, rootMargin: "0px 0px -6% 0px" });
      rvEls.forEach(function (el) { io.observe(el); });
    } else {
      rvEls.forEach(function (el) { el.classList.add("in"); });
    }

    /* animated counters: <span data-count="2400" data-suffix="+"> */
    var counters = document.querySelectorAll("[data-count]");
    if (counters.length && "IntersectionObserver" in window && !reduced) {
      var cio = new IntersectionObserver(function (entries) {
        entries.forEach(function (en) {
          if (!en.isIntersecting) return;
          cio.unobserve(en.target);
          var el = en.target, target = parseFloat(el.getAttribute("data-count")),
              suffix = el.getAttribute("data-suffix") || "", prefix = el.getAttribute("data-prefix") || "",
              dur = 1300, t0 = performance.now();
          (function tick(t) {
            var p = Math.min(1, (t - t0) / dur), eased = 1 - Math.pow(1 - p, 3);
            var v = target * eased;
            el.textContent = prefix + (target % 1 ? v.toFixed(1) : Math.round(v).toLocaleString("en-IN")) + suffix;
            if (p < 1) requestAnimationFrame(tick);
          })(t0);
        });
      }, { threshold: 0.4 });
      counters.forEach(function (el) { cio.observe(el); });
    }

    /* hero canvas: animated intraday line + candles drift behind the collage */
    var canvas = document.getElementById("hero-canvas");
    if (canvas && !reduced) {
      var ctx = canvas.getContext("2d"), W, H, pts = [], t = 0;
      function size() {
        var r = canvas.parentElement.getBoundingClientRect();
        W = canvas.width = Math.max(320, r.width); H = canvas.height = Math.max(260, r.height);
      }
      size(); window.addEventListener("resize", size);
      for (var i = 0; i < 90; i++) pts.push(0.55 + 0.18 * Math.sin(i / 7) + 0.10 * Math.sin(i / 3.1));
      (function draw() {
        t += 0.016;
        ctx.clearRect(0, 0, W, H);
        /* grid */
        ctx.strokeStyle = "rgba(79,70,229,.07)"; ctx.lineWidth = 1;
        for (var gy = 0; gy < H; gy += 44) { ctx.beginPath(); ctx.moveTo(0, gy); ctx.lineTo(W, gy); ctx.stroke(); }
        /* area fill */
        ctx.beginPath(); ctx.moveTo(0, H);
        pts.forEach(function (p, i) {
          var x = (i / (pts.length - 1)) * W;
          var y = H * (0.5 + (p - 0.45) * 0.9 + 0.05 * Math.sin(t * 1.6 + i / 5));
          ctx.lineTo(x, y);
        });
        ctx.lineTo(W, H); ctx.closePath();
        var grad = ctx.createLinearGradient(0, 0, 0, H);
        grad.addColorStop(0, "rgba(79,70,229,.16)"); grad.addColorStop(1, "rgba(11,138,75,.02)");
        ctx.fillStyle = grad; ctx.fill();
        /* line */
        ctx.beginPath();
        pts.forEach(function (p, i) {
          var x = (i / (pts.length - 1)) * W;
          var y = H * (0.5 + (p - 0.45) * 0.9 + 0.05 * Math.sin(t * 1.6 + i / 5));
          if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
        });
        ctx.strokeStyle = "#4F46E5"; ctx.lineWidth = 2.2; ctx.lineJoin = "round"; ctx.stroke();
        /* drifting candles */
        for (var c = 0; c < 14; c++) {
          var cx = ((c * 97 + t * 22) % (W + 60)) - 30;
          var base = H * (0.62 + 0.16 * Math.sin(c * 1.7 + t * 0.4));
          var up = Math.sin(t * 2 + c) > 0;
          ctx.strokeStyle = up ? "rgba(11,138,75,.35)" : "rgba(220,38,69,.32)";
          ctx.fillStyle = up ? "rgba(11,138,75,.16)" : "rgba(220,38,69,.14)";
          ctx.lineWidth = 1.4;
          ctx.beginPath(); ctx.moveTo(cx, base - 14); ctx.lineTo(cx, base + 14); ctx.stroke();
          ctx.fillRect(cx - 4, base - 8, 8, 16);
        }
        requestAnimationFrame(draw);
      })();
    }

    /* parallax tilt on hero collage + feature shots */
    if (!reduced && window.matchMedia("(pointer:fine)").matches) {
      document.querySelectorAll("[data-tilt]").forEach(function (el) {
        var hero = el.closest(".hero") || document.body;
        hero.addEventListener("mousemove", function (e) {
          var r = el.getBoundingClientRect();
          var dx = (e.clientX - (r.left + r.width / 2)) / r.width;
          var dy = (e.clientY - (r.top + r.height / 2)) / r.height;
          el.style.transform = "perspective(900px) rotateY(" + (dx * 4).toFixed(2) + "deg) rotateX(" + (-dy * 3).toFixed(2) + "deg)";
        });
        hero.addEventListener("mouseleave", function () { el.style.transform = ""; });
      });
    }
  });

  /* number flash helper for live pages: flash(el, +1|-1) */
  window.bmlFlash = function (el, dir) {
    if (!el || reduced) return;
    el.classList.remove("flash-up", "flash-down");
    void el.offsetWidth;
    el.classList.add(dir >= 0 ? "flash-up" : "flash-down");
  };
})();
