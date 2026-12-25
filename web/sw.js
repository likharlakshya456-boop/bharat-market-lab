/* Bharat Market Lab — lightweight PWA service worker.
 * Policy:
 *  - /api/* is ALWAYS network-only (never cache live market quotes).
 *  - HTML navigations are network-first with offline cache fallback for
 *    reference/personal pages (journal, watchlists, glossary, tools).
 *  - Static CSS/JS/SVG/icons use stale-while-revalidate.
 */
const CACHE_NAME = "bml-static-v2026-12-24a";
const OFFLINE_ASSETS = [
  "/palette.css?v=1",
  "/site.css?v=1",
  "/motion.css?v=1",
  "/theme.js?v=1",
  "/site.js?v=1",
  "/motion.js?v=1",
  "/cmdk.js?v=1",
  "/snapshot.js?v=1",
  "/favicon.svg",
  "/manifest.webmanifest",
  "/journal.html",
  "/watchlists.html",
  "/glossary.html",
  "/tools.html"
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME)
      .then((cache) => cache.addAll(OFFLINE_ASSETS).catch(() => {}))
      .then(() => self.skipWaiting())
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(keys.filter((k) => k !== CACHE_NAME).map((k) => caches.delete(k)))
    ).then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;

  // Never cache live market API responses.
  if (url.pathname.startsWith("/api/")) return;

  // Network-first for HTML documents so deploys are seen immediately.
  if (req.mode === "navigate" || (req.headers.get("accept") || "").includes("text/html")) {
    event.respondWith(
      fetch(req)
        .then((res) => {
          if (res && res.ok) {
            const copy = res.clone();
            caches.open(CACHE_NAME).then((c) => c.put(req, copy)).catch(() => {});
          }
          return res;
        })
        .catch(() => caches.match(req).then((hit) => hit || caches.match("/glossary.html")))
    );
    return;
  }

  // Stale-while-revalidate for static assets.
  event.respondWith(
    caches.match(req).then((cached) => {
      const fresh = fetch(req).then((res) => {
        if (res && res.ok) {
          const copy = res.clone();
          caches.open(CACHE_NAME).then((c) => c.put(req, copy)).catch(() => {});
        }
        return res;
      }).catch(() => cached);
      return cached || fresh;
    })
  );
});
