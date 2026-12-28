// Deterministic tests for the Pages /api proxy function (functions/api/[[path]].js).
// No network: global fetch is stubbed; every case is a fixture.
import test from 'node:test';
import assert from 'node:assert/strict';
import { pathToFileURL } from 'node:url';
import { resolve } from 'node:path';

const FN = pathToFileURL(resolve('functions/api/[[path]].js')).href;
const { onRequest } = await import(FN);

const ctx = (url, { method = 'GET', body = null, origin = 'https://origin.example', headers = {}, extraEnv = {} } = {}) => ({
  request: new Request(url, { method, body, headers }),
  env: origin === null ? { ...extraEnv } : { API_ORIGIN: origin, ...extraEnv },
});
const json = async res => ({ status: res.status, ct: res.headers.get('content-type'), cache: res.headers.get('cache-control'), body: res.status === 204 ? null : await res.json() });

async function withFetch(stub, fn) {
  const saved = globalThis.fetch;
  globalThis.fetch = stub;
  try { return await fn(); } finally { globalThis.fetch = saved; }
}

const upstreamJson = (status, body) =>
  new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } });

test('missing, non-https or non-bare origin is a JSON 503, never a fetch', async () => {
  for (const origin of [null, '', 'http://origin.example', 'https://ok.example/evil?x=1', 'https://ok.example/path']) {
    const out = await withFetch(async () => { throw new Error('must not fetch'); },
      async () => json(await onRequest(ctx('https://site.example/api/status', { origin }))));
    assert.equal(out.status, 503, `origin ${origin}`);
    assert.match(out.ct, /application\/json/);
    assert.equal(out.cache, 'no-store');
    assert.match(out.body.error, /not configured/);
  }
});

test('ephemeral trycloudflare origin is refused unless explicitly allowed', async () => {
  const eph = 'https://abc-def.trycloudflare.com';
  const refused = await withFetch(async () => { throw new Error('must not fetch'); },
    async () => json(await onRequest(ctx('https://site.example/api/status', { origin: eph }))));
  assert.equal(refused.status, 503);
  assert.match(refused.body.detail, /ephemeral/);
  const allowed = await withFetch(async () => upstreamJson(200, { ok: 1 }),
    async () => json(await onRequest(ctx('https://site.example/api/status', { origin: eph, extraEnv: { ALLOW_EPHEMERAL_ORIGIN: '1' } }))));
  assert.equal(allowed.status, 200);
});

test('only /api/ paths are proxied', async () => {
  const out = await withFetch(async () => { throw new Error('must not fetch'); },
    async () => json(await onRequest(ctx('https://site.example/tools.html'))));
  assert.equal(out.status, 404);
  assert.equal(out.body.error, 'not found');
});

test('JSON upstream passes through with status intact', async () => {
  const seen = {};
  const out = await withFetch(async (url, init) => {
    seen.url = url; seen.headers = init.headers;
    return upstreamJson(503, { error: 'deliberate upstream error' });
  }, async () => json(await onRequest(ctx('https://site.example/api/tick?syms=NIFTY', {
    headers: { 'cf-connecting-ip': '203.0.113.9', 'x-keep': 'yes', cookie: 'session=abc' },
  }))));
  assert.equal(out.status, 503);
  assert.deepEqual(out.body, { error: 'deliberate upstream error' });
  assert.equal(seen.url, 'https://origin.example/api/tick?syms=NIFTY');
  assert.equal(seen.headers.get('cf-connecting-ip'), null);
  assert.equal(seen.headers.get('cookie'), null);
  assert.equal(seen.headers.get('x-keep'), 'yes');
});

test('HTML upstream is converted to a JSON 502, never returned as success', async () => {
  const out = await withFetch(
    async () => new Response('<!doctype html><title>Bharat Market Lab</title>', { status: 200, headers: { 'content-type': 'text/html; charset=utf-8' } }),
    async () => json(await onRequest(ctx('https://site.example/api/status'))));
  assert.equal(out.status, 502);
  assert.match(out.ct, /application\/json/);
  assert.equal(out.body.error, 'api backend returned a non-JSON response');
  assert.equal(out.body.upstream_status, 200);
  assert.match(out.body.upstream_content_type, /text\/html/);
  assert.equal(out.body.snippet, undefined, 'upstream body must not leak');
});

test('invalid JSON upstream is converted to a JSON 502', async () => {
  const out = await withFetch(
    async () => new Response('{"broken": ', { status: 200, headers: { 'content-type': 'application/json' } }),
    async () => json(await onRequest(ctx('https://site.example/api/pulse'))));
  assert.equal(out.status, 502);
  assert.equal(out.body.error, 'api backend returned invalid JSON');
});

test('DNS failure and timeout are JSON 503', async () => {
  for (const err of [new Error('getaddrinfo ENOTFOUND'), Object.assign(new Error('timed out'), { name: 'TimeoutError' })]) {
    const out = await withFetch(async () => { throw err; },
      async () => json(await onRequest(ctx('https://site.example/api/global'))));
    assert.equal(out.status, 503);
    assert.equal(out.body.error, 'api backend unavailable');
  }
});

test('provider 401 stays a JSON 401, not a success', async () => {
  const out = await withFetch(async () => upstreamJson(401, { error: 'needs re-authentication' }),
    async () => json(await onRequest(ctx('https://site.example/api/sm/live'))));
  assert.equal(out.status, 401);
  assert.equal(out.body.error, 'needs re-authentication');
});

test('oversized request bodies are refused before fetch', async () => {
  const big = 'x'.repeat(1024 * 1024 + 1);
  const out = await withFetch(async () => { throw new Error('must not fetch'); },
    async () => json(await onRequest(ctx('https://site.example/api/paper/order', {
      method: 'POST', body: big, headers: { 'content-type': 'text/plain' },
    }))));
  assert.equal(out.status, 413);
});

test('POST body is forwarded', async () => {
  let got = null;
  await withFetch(async (url, init) => {
    got = await new Request(url, init).text();
    return upstreamJson(200, { ok: true });
  }, async () => onRequest(ctx('https://site.example/api/paper/order', {
    method: 'POST', body: JSON.stringify({ sym: 'NIFTY', side: 'BUY' }),
    headers: { 'content-type': 'application/json' },
  })));
  assert.deepEqual(JSON.parse(got), { sym: 'NIFTY', side: 'BUY' });
});

test('304 Not Modified forwards ETag and Server-Timing with empty body', async () => {
  const site = 'https' + '://site.example/api/pulse';
  const res = await withFetch(async () => new Response(null, {
    status: 304,
    headers: { etag: 'W/"abc123"', 'server-timing': 'app-ram;dur=0.4' },
  }), async () => onRequest(ctx(site, { headers: { 'if-none-match': 'W/"abc123"' } })));
  assert.equal(res.status, 304);
  assert.equal(res.headers.get('etag'), 'W/"abc123"');
  assert.equal(res.headers.get('cache-control'), 'no-store');
  assert.match(res.headers.get('server-timing') || '', /app-ram;dur=0\.4.*cf-proxy;dur=/);
  assert.equal(await res.text(), '');
});

test('200 JSON forwards ETag and combines Server-Timing', async () => {
  const site = 'https' + '://site.example/api/pulse';
  const res = await withFetch(async () => new Response(JSON.stringify({ ok: 1 }), {
    status: 200,
    headers: { 'content-type': 'application/json', etag: 'W/"def456"', 'server-timing': 'app-ram;dur=0.2' },
  }), async () => onRequest(ctx(site)));
  assert.equal(res.status, 200);
  assert.equal(res.headers.get('etag'), 'W/"def456"');
  assert.match(res.headers.get('server-timing') || '', /app-ram;dur=0\.2.*cf-proxy;dur=/);
  assert.deepEqual(await res.json(), { ok: 1 });
});

test('/api/stream/* SSE passes through unbuffered with text/event-stream', async () => {
  const site = 'https' + '://site.example/api/stream/pulse';
  const payload = 'event: pulse\ndata: {"ok":true}\n\n';
  const res = await withFetch(async () => new Response(payload, {
    status: 200,
    headers: { 'content-type': 'text/event-stream; charset=utf-8' },
  }), async () => onRequest(ctx(site)));
  assert.equal(res.status, 200);
  assert.match(res.headers.get('content-type') || '', /text\/event-stream/);
  assert.equal(res.headers.get('cache-control'), 'no-store');
  assert.equal(res.headers.get('x-accel-buffering'), 'no');
  assert.equal(await res.text(), payload);
});

test('edge SWR cache serves warm /api/pulse GET in-isolate without hitting origin twice', async () => {
  let hits = 0;
  const site = 'https' + '://site.example/api/pulse?edge_test=1';
  const waitUntil = () => {};
  await withFetch(async () => {
    hits += 1;
    return new Response(JSON.stringify({ ok: 1, hit: hits }), {
      status: 200,
      headers: { 'content-type': 'application/json', etag: '"edge1"', 'server-timing': 'app;dur=0.5' },
    });
  }, async () => {
    const r1 = await onRequest({ ...ctx(site), waitUntil });
    assert.equal(r1.status, 200);
    assert.equal(hits, 1);
    const r2 = await onRequest({ ...ctx(site), waitUntil });
    assert.equal(r2.status, 200);
    assert.equal(hits, 1, 'second call within freshMs must hit edge cache');
    assert.equal(r2.headers.get('cache-control'), 'no-store');
    assert.match(r2.headers.get('server-timing') || '', /cf-edge;desc=HIT/);
    const r3 = await onRequest({ ...ctx(site, { headers: { 'if-none-match': '"edge1"' } }), waitUntil });
    assert.equal(r3.status, 304);
    assert.equal(hits, 1);
  });
});
