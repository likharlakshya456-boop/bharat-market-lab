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

    /* reveal on scroll — generous rootMargin so fast scrolls never catch
       a heading or card still at opacity 0 */
    var rvEls = Array.prototype.slice.call(document.querySelectorAll(".rv"));
    if (("IntersectionObserver" in window) && rvEls.length) {
      var io = new IntersectionObserver(function (entries) {
        entries.forEach(function (en) {
          /* isIntersecting covers normal scrolling; top < 0 catches elements a
             fast scroll jumped past before their callback ever fired */
          if (en.isIntersecting || en.boundingClientRect.top < 0) {
            en.target.classList.add("in"); io.unobserve(en.target);
          }
        });
      }, { threshold: 0.08, rootMargin: "200px 0px 200px 0px" });
      rvEls.forEach(function (el) { io.observe(el); });

      /* belt-and-braces sweep after every scroll/resize: reveal anything at or
         above the viewport bottom (plus the same 200px margin). Elements still
         below stay hidden so the reveal animation is preserved. */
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

    /* wake lazy images well before they scroll into view, so a fast flick
       through a gallery never lands on blank frames */
    var lazyImgs = document.querySelectorAll('img[loading="lazy"]');
    if (("IntersectionObserver" in window) && lazyImgs.length) {
      var iio = new IntersectionObserver(function (entries) {
        entries.forEach(function (en) {
          if (en.isIntersecting) { en.target.loading = "eager"; iio.unobserve(en.target); }
        });
      }, { rootMargin: "600px 0px 600px 0px" });
      lazyImgs.forEach(function (img) { iio.observe(img); });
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

    /* headline word stagger for [data-stagger] */
    if (!reduced) {
      document.querySelectorAll("[data-stagger]").forEach(function (h) {
        var delay = 0.1;
        (function walk(node) {
          Array.prototype.slice.call(node.childNodes).forEach(function (n) {
            if (n.nodeType === 3) {
              var frag = document.createDocumentFragment();
              n.textContent.split(/(\s+)/).forEach(function (part) {
                if (!part) return;
                if (/^\s+$/.test(part)) { frag.appendChild(document.createTextNode(" ")); return; }
                var sp = document.createElement("span"); sp.className = "wm";
                sp.style.setProperty("--wd", (delay += 0.045) + "s"); sp.textContent = part;
                frag.appendChild(sp);
              });
              node.replaceChild(frag, n);
            } else if (n.nodeType === 1 && n.tagName !== "BR") { walk(n); }
          });
        })(h);
      });
    }

    /* hero canvas: a quiet contour drift behind the hero. Throttled to ~30fps,
       paused while the tab is hidden or the hero is off-screen, and skipped
       entirely for data-saver connections — decoration never costs cycles. */
    var canvas = document.getElementById("hero-canvas");
    var saveData = !!(navigator.connection && navigator.connection.saveData);
    if (canvas && !reduced && !saveData) {
      var ctx = canvas.getContext("2d"), W, H, pts = [], t = 0, lastDraw = 0, heroVisible = true;
      if ("IntersectionObserver" in window) {
        new IntersectionObserver(function (en) { heroVisible = en[0].isIntersecting; }, { threshold: 0.02 }).observe(canvas);
      }
      function size() {
        var r = canvas.parentElement.getBoundingClientRect();
        W = canvas.width = Math.max(320, r.width); H = canvas.height = Math.max(260, r.height);
      }
      size(); window.addEventListener("resize", size);
      for (var i = 0; i < 90; i++) pts.push(0.55 + 0.18 * Math.sin(i / 7) + 0.10 * Math.sin(i / 3.1));
      (function draw(now) {
        requestAnimationFrame(draw);
        if (document.hidden || !heroVisible) return;
        if (now - lastDraw < 33) return;   // ~30fps is plenty for a slow drift
        lastDraw = now;
        t += 0.033;
        ctx.clearRect(0, 0, W, H);
        /* grid */
        ctx.strokeStyle = "rgba(11,95,68,.07)"; ctx.lineWidth = 1;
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
        grad.addColorStop(0, "rgba(11,95,68,.16)"); grad.addColorStop(1, "rgba(10,138,75,.03)");
        ctx.fillStyle = grad; ctx.fill();
        /* line */
        ctx.beginPath();
        pts.forEach(function (p, i) {
          var x = (i / (pts.length - 1)) * W;
          var y = H * (0.5 + (p - 0.45) * 0.9 + 0.05 * Math.sin(t * 1.6 + i / 5));
          if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
        });
        ctx.strokeStyle = (window.bmlCss ? window.bmlCss("var(--forest)") : "rgba(11,95,68,.9)"); ctx.lineWidth = 2.2; ctx.lineJoin = "round"; ctx.stroke();
        /* drifting candles */
        for (var c = 0; c < 14; c++) {
          var cx = ((c * 97 + t * 10) % (W + 60)) - 30;
          var base = H * (0.62 + 0.16 * Math.sin(c * 1.7 + t * 0.4));
          var up = Math.sin(t * 2 + c) > 0;
          ctx.strokeStyle = up ? "rgba(10,138,75,.35)" : "rgba(217,58,74,.32)";
          ctx.fillStyle = up ? "rgba(10,138,75,.16)" : "rgba(217,58,74,.14)";
          ctx.lineWidth = 1.4;
          ctx.beginPath(); ctx.moveTo(cx, base - 14); ctx.lineTo(cx, base + 14); ctx.stroke();
          ctx.fillRect(cx - 4, base - 8, 8, 16);
        }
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
          el.style.transform = "perspective(900px) rotateY(" + (dx * 1.5).toFixed(2) + "deg) rotateX(" + (-dy * 1).toFixed(2) + "deg)";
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
