// Bharat Market Lab — Pages Function: /api/* proxy to a stable origin.
//
// Pages serves the static site; this function is the only thing that talks to
// the market backend. Contract:
//
//   * Only paths under /api/ are proxied; everything else is a JSON 404.
//   * The origin comes solely from the API_ORIGIN secret (server-side, never
//     in browser code) and must be a stable HTTPS host. Ephemeral
//     *.trycloudflare.com origins are refused unless ALLOW_EPHEMERAL_ORIGIN=1
//     is explicitly set (local/staging experiments only).
//   * A missing/unreachable backend is a deliberate JSON 503; an upstream
//     that answers with HTML or invalid JSON is a JSON 502. An API client
//     can never receive the site shell or a Cloudflare error page as data.
//   * Bodies are capped, responses are never publicly cached, and upstream
//     error details are reduced to safe fields.
const MAX_BODY_BYTES = 1024 * 1024;
const UPSTREAM_TIMEOUT_MS = 30000;

async function onRequest(context) {
  const { request, env } = context;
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

  const init = {
    method: request.method,
    headers,
    redirect: "manual",
    signal: AbortSignal.timeout(UPSTREAM_TIMEOUT_MS),
  };
  if (request.method !== "GET" && request.method !== "HEAD") {
    const body = await request.arrayBuffer();
    if (body.byteLength > MAX_BODY_BYTES) {
      return json(413, { error: "request body too large", limit_bytes: MAX_BODY_BYTES });
    }
    init.body = body;
  }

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

  const ctype = (res.headers.get("content-type") || "").toLowerCase();
  const text = await res.text();
  if (request.method === "HEAD" || res.status === 204) {
    return new Response(null, {
      status: res.status,
      headers: {
        "content-type": "application/json; charset=utf-8",
        "cache-control": "no-store",
        "x-content-type-options": "nosniff",
      },
    });
  }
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
  return new Response(text, {
    status: res.status,
    headers: {
      "content-type": "application/json; charset=utf-8",
      "cache-control": "no-store",
      "x-content-type-options": "nosniff",
    },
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
