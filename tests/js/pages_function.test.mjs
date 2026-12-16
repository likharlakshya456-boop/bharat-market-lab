// Deterministic tests for the Pages /api proxy function (functions/api/[[path]].js).
// No network: global fetch is stubbed; every case is a fixture.
import test from 'node:test';
import assert from 'node:assert/strict';
import { pathToFileURL } from 'node:url';
import { resolve } from 'node:path';

const FN = pathToFileURL(resolve('functions/api/[[path]].js')).href;
const { onRequest } = await import(FN);

const ctx = (url, { method = 'GET', body = null, origin = 'https://origin.example', headers = {} } = {}) => ({
  request: new Request(url, { method, body, headers }),
  env: origin === null ? {} : { API_ORIGIN: origin },
});
const json = async res => ({ status: res.status, ct: res.headers.get('content-type'), body: await res.json() });

async function withFetch(stub, fn) {
  const saved = globalThis.fetch;
  globalThis.fetch = stub;
  try { return await fn(); } finally { globalThis.fetch = saved; }
}

test('unconfigured or non-https origin is a JSON 502, never a fetch', async () => {
  for (const origin of [null, '', 'http://origin.example', 'https://ok.example/evil?x=1']) {
    const out = await withFetch(async () => { throw new Error('must not fetch'); },
      async () => json(await onRequest(ctx('https://site.example/api/status', { origin }))));
    assert.equal(out.status, 502, `origin ${origin}`);
    assert.match(out.ct, /application\/json/);
    assert.match(out.body.error, /not configured/);
  }
});

test('only /api/ paths are proxied', async () => {
  const out = await withFetch(async () => { throw new Error('must not fetch'); },
    async () => json(await onRequest(ctx('https://site.example/tools.html'))));
  assert.equal(out.status, 404);
  assert.equal(out.body.error, 'not found');
});

test('JSON upstream passes through with status intact', async () => {
  const seen = {};
  const upstream = (status, body) => new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } });
  const out = await withFetch(async (url, init) => {
    seen.url = url; seen.headers = init.headers;
    return upstream(503, { error: 'deliberate upstream error' });
  }, async () => json(await onRequest(ctx('https://site.example/api/tick?syms=NIFTY', {
    headers: { 'cf-connecting-ip': '203.0.113.9', 'x-keep': 'yes' },
  }))));
  assert.equal(out.status, 503);
  assert.deepEqual(out.body, { error: 'deliberate upstream error' });
  assert.equal(seen.url, 'https://origin.example/api/tick?syms=NIFTY');
  assert.equal(seen.headers.get('cf-connecting-ip'), null);
  assert.equal(seen.headers.get('x-keep'), 'yes');
});

test('HTML upstream is converted to a JSON 502, never returned as success', async () => {
  const out = await withFetch(
    async () => new Response('<!doctype html><title>Bharat Market Lab</title>', { status: 200, headers: { 'content-type': 'text/html; charset=utf-8' } }),
    async () => json(await onRequest(ctx('https://site.example/api/status'))));
  assert.equal(out.status, 502);
  assert.match(out.ct, /application\/json/);
  assert.equal(out.body.error, 'origin returned non-JSON');
  assert.equal(out.body.upstream_status, 200);
  assert.match(out.body.upstream_content_type, /text\/html/);
});

test('unreachable upstream is a JSON 502', async () => {
  const out = await withFetch(async () => { throw new Error('ECONNREFUSED'); },
    async () => json(await onRequest(ctx('https://site.example/api/pulse'))));
  assert.equal(out.status, 502);
  assert.equal(out.body.error, 'live origin unreachable');
});

test('POST body is forwarded', async () => {
  let got = null;
  await withFetch(async (url, init) => {
    got = await new Request(url, init).text();
    return new Response(JSON.stringify({ ok: true }), { headers: { 'content-type': 'application/json' } });
  }, async () => onRequest(ctx('https://site.example/api/paper/order', {
    method: 'POST', body: JSON.stringify({ sym: 'NIFTY', side: 'BUY' }),
    headers: { 'content-type': 'application/json' },
  })));
  assert.deepEqual(JSON.parse(got), { sym: 'NIFTY', side: 'BUY' });
});
