// Bharat Market Lab — Pages Function: proxy /api/* to the live origin.
//
// The permanent pages.dev deployment is static; this function makes it fully
// live by forwarding API calls to the Mac server behind the Cloudflare
// tunnel. The origin URL lives in the API_ORIGIN Pages secret (never in
// code) and is rotated by ops/live_watchdog.py whenever the quick-tunnel
// URL changes (see ops/deploy_pages.sh). Only paths under /api/ are ever
// proxied, and the target host comes solely from the secret — requests
// cannot steer it elsewhere.
export async function onRequest(context) {
  const { request, env } = context;
  const origin = String(env.API_ORIGIN || "").replace(/\/+$/, "");
  const url = new URL(request.url);

  const jsonError = (status, msg) =>
    new Response(JSON.stringify({ error: msg }), {
      status,
      headers: { "content-type": "application/json", "cache-control": "no-store" },
    });

  if (!/^https:\/\/[a-z0-9.-]+(?::\d+)?$/i.test(origin)) {
    return jsonError(502, "api origin not configured");
  }
  if (!url.pathname.startsWith("/api/")) {
    return jsonError(404, "not found");
  }

  const target = origin + url.pathname + url.search;
  const headers = new Headers(request.headers);
  headers.delete("host");
  headers.delete("cf-connecting-ip");
  headers.delete("cf-ipcountry");
  headers.delete("cf-ray");
  headers.delete("cf-visitor");

  const init = {
    method: request.method,
    headers,
    redirect: "manual",
    signal: AbortSignal.timeout(30000),
  };
  if (request.method !== "GET" && request.method !== "HEAD") {
    // API payloads are small JSON; buffering avoids duplex-stream quirks.
    init.body = await request.arrayBuffer();
  }

  try {
    const res = await fetch(target, init);
    const ctype = (res.headers.get("content-type") || "").toLowerCase();
    if (!ctype.includes("application/json")) {
      // Never hand an HTML shell (or any non-JSON body) back to an API
      // client as if it were data. Report the upstream truth instead.
      const text = await res.text();
      return new Response(
        JSON.stringify({
          error: "origin returned non-JSON",
          upstream_status: res.status,
          upstream_content_type: ctype || null,
          snippet: text.slice(0, 160),
        }),
        {
          status: 502,
          headers: { "content-type": "application/json", "cache-control": "no-store" },
        }
      );
    }
    return new Response(res.body, res);
  } catch (err) {
    return jsonError(502, "live origin unreachable");
  }
}
