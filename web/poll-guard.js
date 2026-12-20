/* Bharat Market Lab — shared polling scheduler (Task 2).
 *
 * One scheduler for all data jobs. Each job declares {name, everyMs, fn}.
 *
 * Rules:
 *   • Paused while document.hidden; fires immediately on visibilitychange
 *     so returning to the tab feels instant, not stale.
 *   • Session-aware intervals: market hours (09:15-15:35 IST, Mon-Fri,
 *     not an NSE holiday) → job's everyMs; market closed → ≥60s;
 *     weekends/holidays → ≥300s.
 *   • Backoff on failure: 1 failure doubles the interval (cap 60s);
 *     3 consecutive failures shows "feed offline" and stops hammering;
 *     recovers on next success.
 *   • Honours navigator.connection.saveData / slow effectiveType → minutes
 *     instead of seconds, shows a "Lite" indicator.
 *   • Lite mode toggle (terminal header): tape + pulse only, everything
 *     else paused. Persisted in localStorage key `bml-lite`.
 *   • No overlap: never two in-flight requests for the same job.
 *
 * Usage:
 *   PollGuard.register("pulse", 2000, async () => { ... });
 *   PollGuard.start();   // call once after DOM ready
 */

"use strict";

(function () {
  const JOBS = new Map();      // name -> Job
  let started = false;
  let lite = false;
  let session = "unknown";     // open | closed | unknown
  let isLite = false;

  // ---- configuration -------------------------------------------------------
  const MARKET_OPEN = { h: 9, m: 15 };   // 09:15 IST
  const MARKET_CLOSE = { h: 15, m: 35 }; // 15:35 IST
  const MAX_BACKOFF_MS = 60000;          // cap interval at 60s
  const MAX_FAILURES = 3;                // 3 consecutive failures → feed-down

  // ---- lite mode (persisted) ----------------------------------------------
  function loadLite() {
    try {
      return localStorage.getItem("bml-lite") === "1";
    } catch (e) { return false; }
  }
  function saveLite(v) {
    try { localStorage.setItem("bml-lite", v ? "1" : "0"); } catch (e) {}
  }
  function setLite(v) {
    isLite = !!v;
    saveLite(isLite);
    const toggle = document.getElementById("bml-lite-toggle");
    if (toggle) {
      toggle.textContent = isLite ? "Lite: on" : "Lite: off";
      toggle.classList.toggle("on", isLite);
      toggle.setAttribute("aria-pressed", isLite ? "true" : "false");
    }
    const el = document.getElementById("bml-lite-indicator");
    if (el) {
      el.textContent = isLite ? "Lite" : "";
      el.classList.toggle("on", isLite);
    }
    // Re-evaluate all job intervals under the new mode.
    for (const job of JOBS.values()) job.schedule();
  }
  function toggleLite() { setLite(!isLite); }

  // ---- session awareness ---------------------------------------------------
  // Fetch market status from /api/pulse (returns {market, indices, age}).
  // Falls back to "unknown" on error; unknown is treated conservatively
  // as closed-ish (≥60s).
  async function refreshSession() {
    try {
      const r = await fetch("/api/pulse", {cache: "no-store"});
      if (!r.ok) throw new Error("status " + r.status);
      const d = await r.json();
      session = d.market || "unknown";
    } catch (e) {
      session = "unknown";
    }
    return session;
  }

  function nowIST() {
    return new Date(new Date().toLocaleString("en-US", {timeZone: "Asia/Kolkata"}));
  }

  function isMarketHours() {
    if (session === "open") return true;
    if (session === "closed") return false;
    // unknown: fall back to time-of-day heuristic
    const now = nowIST();
    const dow = now.getDay(); // 0=Sun, 1=Mon, ..., 6=Sat
    if (dow === 0 || dow === 6) return false;
    const h = now.getHours(), mi = now.getMinutes();
    const nowMin = h * 60 + mi;
    const openMin = MARKET_OPEN.h * 60 + MARKET_OPEN.m;
    const closeMin = MARKET_CLOSE.h * 60 + MARKET_CLOSE.m;
    return nowMin >= openMin && nowMin < closeMin;
  }

  function baseIntervalMs(everyMs, name) {
    // Lite mode: only pulse/tape jobs run; everything else pauses.
    if (isLite && name !== "pulse" && name !== "clock") return Infinity;
    if (!isMarketHours()) {
      const now = nowIST();
      const dow = now.getDay();
      if (dow === 0 || dow === 6) return 300000; // weekend: 5 min
      return 60000; // market closed: 1 min
    }
    return everyMs; // market open: job's own interval
  }

  // ---- connection awareness ------------------------------------------------
  function connectionFactor() {
    try {
      const c = navigator.connection || navigator.mozConnection || navigator.webkitConnection;
      if (!c) return 1;
      if (c.saveData) return 60; // minutes instead of seconds
      const et = c.effectiveType || "";
      if (et === "slow-2g" || et === "2g") return 60;
      if (et === "3g") return 10;
    } catch (e) {}
    return 1;
  }

  // ---- Job -----------------------------------------------------------------
  class Job {
    constructor(name, everyMs, fn) {
      this.name = name;
      this.everyMs = everyMs;
      this.fn = fn;
      this.timer = null;
      this.inFlight = false;
      this.failures = 0;
      this.intervalMs = everyMs;
      this.enabled = true;
    }

    effectiveInterval() {
      const base = baseIntervalMs(this.everyMs, this.name);
      if (!isFinite(base)) return Infinity;
      const factor = connectionFactor();
      const scaled = base * factor;
      return Math.min(Math.max(scaled, this.intervalMs > this.everyMs ? this.intervalMs : scaled), MAX_BACKOFF_MS * Math.max(1, factor === 60 ? 5 : 1));
    }

    run() {
      if (!this.enabled || this.inFlight || document.hidden) return;
      if (isLite && this.name !== "pulse" && this.name !== "clock") return;
      this.inFlight = true;
      const started = Date.now();
      Promise.resolve()
        .then(() => this.fn())
        .then(() => {
          const hadFailures = this.failures > 0;
          this.failures = 0;
          this.intervalMs = this.everyMs; // reset backoff on success
          if (hadFailures) this.recover();
        })
        .catch((e) => {
          this.failures += 1;
          if (this.failures >= MAX_FAILURES) {
            this.enabled = false;
            this.feedDown(e);
          } else {
            // double interval, cap at MAX_BACKOFF_MS
            this.intervalMs = Math.min(Math.max(this.intervalMs, this.everyMs) * 2, MAX_BACKOFF_MS);
          }
        })
        .finally(() => {
          this.inFlight = false;
          if (!this.enabled || document.hidden) return;
          const nextMs = this.effectiveInterval();
          if (!isFinite(nextMs)) return;
          const elapsed = Date.now() - started;
          const delay = Math.max(nextMs - elapsed, 100);
          if (this.timer) clearTimeout(this.timer);
          this.timer = setTimeout(() => this.tick(), delay);
        });
    }

    tick() {
      this.run();
    }

    schedule() {
      if (this.timer) { clearTimeout(this.timer); this.timer = null; }
      if (!this.enabled || document.hidden) return;
      if (isLite && this.name !== "pulse" && this.name !== "clock") return;
      const nextMs = this.effectiveInterval();
      if (!isFinite(nextMs)) return;
      this.timer = setTimeout(() => this.tick(), nextMs);
    }

    feedDown(err) {
      const el = document.getElementById("feed-offline-" + this.name);
      if (el) {
        el.textContent = `Feed offline: ${this.name} (${err.message || err}). Retrying…`;
        el.classList.add("on");
      }
      // Also try a global feed-down indicator
      const global = document.getElementById("feed-offline-global");
      if (global) {
        global.textContent = `Feed offline — ${this.name} failing`;
        global.classList.add("on");
      }
    }

    recover() {
      const el = document.getElementById("feed-offline-" + this.name);
      if (el) { el.classList.remove("on"); el.textContent = ""; }
      const global = document.getElementById("feed-offline-global");
      if (global && !Array.from(JOBS.values()).some(j => j.failures >= MAX_FAILURES && j.enabled === false)) {
        global.classList.remove("on"); global.textContent = "";
      }
    }
  }

  // ---- public API ----------------------------------------------------------
  const PollGuard = {
    register(name, everyMs, fn) {
      if (JOBS.has(name)) {
        console.warn("PollGuard: duplicate job", name);
        return;
      }
      JOBS.set(name, new Job(name, everyMs, fn));
      if (started) JOBS.get(name).schedule();
    },

    start() {
      if (started) return;
      started = true;

      // Lite mode from storage
      setLite(loadLite());

      // Lite mode toggle UI (terminal header)
      const toggle = document.getElementById("bml-lite-toggle");
      if (toggle) {
        toggle.addEventListener("click", toggleLite);
        toggle.textContent = isLite ? "Lite: on" : "Lite: off";
      }

      // Refresh session, then run each job once immediately (so cards never
      // sit on "Loading…" for 60s–300s when closed/weekend) and schedule next.
      refreshSession().then(() => {
        for (const job of JOBS.values()) job.run();
      });

      // Re-check session every minute (market open/close transitions)
      setInterval(refreshSession, 60000);

      // Visibility change: pause when hidden, fire immediately when visible
      document.addEventListener("visibilitychange", () => {
        if (document.hidden) {
          for (const job of JOBS.values()) {
            if (job.timer) { clearTimeout(job.timer); job.timer = null; }
          }
        } else {
          // Fire foreground jobs immediately on return (and retry disabled jobs once)
          for (const job of JOBS.values()) {
            if (job.timer) clearTimeout(job.timer);
            if (!job.enabled) { job.enabled = true; job.failures = 0; job.intervalMs = job.everyMs; }
            if (isLite && job.name !== "pulse" && job.name !== "clock") continue;
            job.timer = setTimeout(() => job.tick(), 0);
          }
        }
      });

      // Network saveData / effectiveType change
      try {
        const c = navigator.connection || navigator.mozConnection || navigator.webkitConnection;
        if (c) c.addEventListener("change", () => {
          for (const job of JOBS.values()) {
            const next = baseIntervalMs(job.everyMs, job.name) * connectionFactor();
            job.intervalMs = isFinite(next) ? next : job.everyMs;
            job.schedule();
          }
        });
      } catch (e) {}
    },

    setLite(v) { setLite(v); },
    isLite() { return isLite; },
    session() { return session; },
  };

  window.PollGuard = PollGuard;

  // Expose a tiny "feed offline" style block if the page wants it.
  const style = document.createElement("style");
  style.textContent = `
    #feed-offline-global, [id^="feed-offline-"] {
      display: none; padding: 6px 10px; background: var(--crimson-100);
      border: 1px solid var(--crimson-200); color: var(--crimson-ink);
      font-size: 11px; margin: 8px 0; border-radius: 6px;
    }
    #feed-offline-global.on, [id^="feed-offline-"].on { display: block; }
    #bml-lite-toggle {
      background: var(--panel); border: 1px solid var(--line); color: var(--ink);
      border-radius: 6px; padding: 4px 8px; font: 700 11px var(--sans);
      cursor: pointer; margin-left: 6px;
    }
    #bml-lite-toggle.on { background: var(--amber-100); color: var(--caution-text); border-color: var(--amber); }
  `;
  document.head.appendChild(style);
})();
