// Bharat Market Lab — Pages Worker: /api/* proxy to a stable cloud origin + static assets.
//
// Pages serves the static site; this worker proxies /api/* to the cloud backend.
// Contract:
//   * Only paths under /api/ are proxied; everything else serves static assets.
//   * The origin comes solely from the API_ORIGIN secret (server-side, never
//     in browser code) and must be a stable HTTPS host. Ephemeral
//     *.trycloudflare.com origins are refused unless ALLOW_EPHEMERAL_ORIGIN=1
//     is explicitly set (local/staging experiments only).
//   * A missing/unreachable backend is a deliberate JSON 503; an upstream
//     that answers with HTML or invalid JSON is a JSON 502.
//   * Bodies are capped, responses are never publicly cached, SSE streams pass
//     through unbuffered, and read-only public market/news GETs use a short-lived
//     edge SWR micro-cache so warm edge responses land in <40 ms.
const MAX_BODY_BYTES = 1024 * 1024;
const UPSTREAM_TIMEOUT_MS = 45000;
const EDGE_CACHE_MAX_ENTRIES = 64;

const EDGE_SWR_RULES = [
  { prefix: "/api/pulse", freshMs: 1500, swrMs: 5000 },
  { prefix: "/api/ready", freshMs: 2000, swrMs: 6000 },
  { prefix: "/api/status", freshMs: 2000, swrMs: 6000 },
  { prefix: "/api/sm/live", freshMs: 2000, swrMs: 6000 },
  { prefix: "/api/global", freshMs: 5000, swrMs: 15000 },
  { prefix: "/api/optionchain", freshMs: 5000, swrMs: 15000 },
  { prefix: "/api/news/", freshMs: 20000, swrMs: 60000 },
];

const _edgeCache = new Map();
const _edgeInflight = new Set();

function edgeRuleFor(pathname) {
  for (const r of EDGE_SWR_RULES) {
    if (pathname === r.prefix || (r.prefix.endsWith("/") && pathname.startsWith(r.prefix))) {
      return r;
    }
  }
  return null;
}

function edgeCacheSet(key, entry) {
  if (_edgeCache.size >= EDGE_CACHE_MAX_ENTRIES && !_edgeCache.has(key)) {
    const oldest = _edgeCache.keys().next().value;
    if (oldest !== undefined) _edgeCache.delete(oldest);
  }
  _edgeCache.set(key, entry);
}

async function onRequest(context) {
  const { request, env } = context;
  const waitUntil =
    typeof context.waitUntil === "function"
      ? (p) => context.waitUntil(p)
      : context.ctx && typeof context.ctx.waitUntil === "function"
        ? (p) => context.ctx.waitUntil(p)
        : null;
  const origin = String(env.API_ORIGIN || "").replace(/\/+$/, "");
  const url = new URL(request.url);

  const json = (status, payload) =>
    new Response(JSON.stringify(payload), {
      status,
      headers: {
        "content-type": "application/json; charset=utf-8",
        "cache-control": "no-store",
        "x-content-type-options": "nosniff",
      },
    });

  if (url.pathname !== "/api" && !url.pathname.startsWith("/api/")) {
    return json(404, { error: "not found" });
  }

  let originHost = "";
  try {
    const parsed = new URL(origin);
    if (parsed.protocol !== "https:" || parsed.pathname !== "/" || parsed.search || parsed.hash) {
      throw new Error("origin must be a bare https origin");
    }
    originHost = parsed.hostname.toLowerCase();
  } catch {
    return json(503, { error: "api backend not configured", detail: "API_ORIGIN is missing or is not a bare https origin" });
  }
  const ephemeral = originHost.endsWith(".trycloudflare.com");
  if (ephemeral && String(env.ALLOW_EPHEMERAL_ORIGIN || "") !== "1") {
    return json(503, {
      error: "api backend not configured",
      detail: "API_ORIGIN points at an ephemeral tunnel; set a stable origin (named tunnel/domain) or ALLOW_EPHEMERAL_ORIGIN=1 for staging",
    });
  }

  const headers = new Headers(request.headers);
  for (const h of ["host", "cf-connecting-ip", "cf-ipcountry", "cf-ray", "cf-visitor", "cookie"]) {
    headers.delete(h);
  }

  const isStream = url.pathname.startsWith("/api/stream/");
  const rule =
    request.method === "GET" && waitUntil && String(env.DISABLE_EDGE_CACHE || "") !== "1"
      ? edgeRuleFor(url.pathname)
      : null;
  const cacheKey = rule ? origin + url.pathname + url.search : null;

  const fetchAndStore = async () => {
    const bgHeaders = new Headers(headers);
    bgHeaders.delete("if-none-match");
    const r = await fetch(origin + url.pathname + url.search, {
      method: "GET",
      headers: bgHeaders,
      redirect: "manual",
      signal: AbortSignal.timeout(UPSTREAM_TIMEOUT_MS),
    });
    const ct = (r.headers.get("content-type") || "").toLowerCase();
    if (r.status === 200 && ct.includes("application/json")) {
      const txt = await r.text();
      JSON.parse(txt);
      edgeCacheSet(cacheKey, {
        text: txt,
        etag: r.headers.get("etag") || null,
        upTiming: r.headers.get("server-timing") || null,
        ts: Date.now(),
      });
    }
  };

  if (rule && cacheKey) {
    const cached = _edgeCache.get(cacheKey);
    if (cached) {
      const ageMs = Date.now() - cached.ts;
      if (ageMs < rule.swrMs) {
        const state = ageMs < rule.freshMs ? "HIT" : "STALE";
        if (state === "STALE" && !_edgeInflight.has(cacheKey)) {
          _edgeInflight.add(cacheKey);
          waitUntil(
            fetchAndStore()
              .catch(() => {})
              .finally(() => _edgeInflight.delete(cacheKey))
          );
        }
        const stHeader = cached.upTiming
          ? `${cached.upTiming}, cf-edge;desc=${state};dur=0.2`
          : `cf-edge;desc=${state};dur=0.2`;
        const inm = request.headers.get("if-none-match");
        if (cached.etag && inm && inm === cached.etag) {
          return new Response(null, {
            status: 304,
            headers: {
              "cache-control": "no-store",
              "x-content-type-options": "nosniff",
              "server-timing": stHeader,
              etag: cached.etag,
            },
          });
        }
        const outHeaders = {
          "content-type": "application/json; charset=utf-8",
          "cache-control": "no-store",
          "x-content-type-options": "nosniff",
          "server-timing": stHeader,
        };
        if (cached.etag) outHeaders["etag"] = cached.etag;
        return new Response(cached.text, { status: 200, headers: outHeaders });
      }
    }
  }

  const init = {
    method: request.method,
    headers,
    redirect: "manual",
    ...(isStream ? {} : { signal: AbortSignal.timeout(UPSTREAM_TIMEOUT_MS) }),
  };
  if (request.method !== "GET" && request.method !== "HEAD") {
    const body = await request.arrayBuffer();
    if (body.byteLength > MAX_BODY_BYTES) {
      return json(413, { error: "request body too large", limit_bytes: MAX_BODY_BYTES });
    }
    init.body = body;
  }

  const startedAt = typeof performance !== "undefined" ? performance.now() : Date.now();
  let res;
  try {
    res = await fetch(origin + url.pathname + url.search, init);
  } catch (err) {
    const timedOut = err && (err.name === "TimeoutError" || err.name === "AbortError");
    return json(503, {
      error: "api backend unavailable",
      detail: timedOut ? "upstream timed out" : "upstream unreachable",
    });
  }
  const proxyMs = ((typeof performance !== "undefined" ? performance.now() : Date.now()) - startedAt).toFixed(1);
  const upTiming = res.headers.get("server-timing");
  const serverTiming = upTiming ? `${upTiming}, cf-proxy;dur=${proxyMs}` : `cf-proxy;dur=${proxyMs}`;
  const etag = res.headers.get("etag");

  const ctype = (res.headers.get("content-type") || "").toLowerCase();

  // Pass Server-Sent Events (/api/stream/*) straight through without buffering.
  if (isStream && res.status === 200 && ctype.includes("text/event-stream")) {
    return new Response(res.body, {
      status: 200,
      headers: {
        "content-type": "text/event-stream; charset=utf-8",
        "cache-control": "no-store",
        "x-content-type-options": "nosniff",
        "x-accel-buffering": "no",
        "server-timing": serverTiming,
      },
    });
  }

  // Fast 304 Not Modified / 204 / HEAD passthrough without body read.
  if (request.method === "HEAD" || res.status === 204 || res.status === 304) {
    const outHeaders = {
      "cache-control": "no-store",
      "x-content-type-options": "nosniff",
      "server-timing": serverTiming,
    };
    if (res.status !== 304) {
      outHeaders["content-type"] = "application/json; charset=utf-8";
    }
    if (etag) outHeaders["etag"] = etag;
    return new Response(null, { status: res.status, headers: outHeaders });
  }

  const text = await res.text();
  if (!ctype.includes("application/json")) {
    return json(502, {
      error: "api backend returned a non-JSON response",
      upstream_status: res.status,
      upstream_content_type: ctype || null,
    });
  }
  try {
    JSON.parse(text);
  } catch {
    return json(502, {
      error: "api backend returned invalid JSON",
      upstream_status: res.status,
    });
  }
  if (rule && cacheKey && res.status === 200) {
    edgeCacheSet(cacheKey, {
      text,
      etag: etag || null,
      upTiming: upTiming || null,
      ts: Date.now(),
    });
  }
  const outHeaders = {
    "content-type": "application/json; charset=utf-8",
    "cache-control": "no-store",
    "x-content-type-options": "nosniff",
    "server-timing": serverTiming,
  };
  if (etag) outHeaders["etag"] = etag;
  return new Response(text, {
    status: res.status,
    headers: outHeaders,
  });
}

export default {
  async fetch(request, env, ctx) {
    const url = new URL(request.url);
    if (url.pathname === "/api" || url.pathname.startsWith("/api/")) {
      return onRequest({ request, env, ctx });
    }
    if (url.pathname === "/landing" || url.pathname === "/landing.html") {
      return Response.redirect(url.origin + "/" + url.search, 301);
    }
    const res = await env.ASSETS.fetch(request);
    if (res.status === 404) {
      const nf = await env.ASSETS.fetch(new Request(new URL("/404.html", url.origin), { method: "GET" }));
      if (nf.ok) {
        const headers = new Headers(nf.headers);
        headers.set("cache-control", "no-store");
        headers.set("x-robots-tag", "noindex, nofollow");
        return new Response(request.method === "HEAD" ? null : nf.body, {
          status: 404,
          statusText: "Not Found",
          headers,
        });
      }
    }
    return res;
  },
};
