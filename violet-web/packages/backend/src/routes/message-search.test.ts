import assert from 'node:assert/strict';
import { test } from 'node:test';
import express from 'express';
import { messageSearchRouter, buildFscmSearchUrl } from './message-search.js';

test('mobile status never searches, including while busy; legacy fallback is limited to null or 404', async () => {
  const app = express();
  app.use('/search', messageSearchRouter);
  const server = app.listen(0, '127.0.0.1');
  await new Promise<void>((resolve) => server.once('listening', resolve));
  const { port } = server.address() as { port: number };
  const originalFetch = globalThis.fetch;
  const paths: string[] = [];
  let code = 200;
  let body: unknown = { enabled: true, active: true };
  globalThis.fetch = async (input, options) => {
    const url = new URL(String(input));
    if (url.port === String(port)) return originalFetch(input, options);
    paths.push(url.pathname);
    return url.pathname === '/mobile/status'
      ? new Response(JSON.stringify(body), { status: code }) : new Response('[]');
  };
  try {
    const check = () => fetch(`http://127.0.0.1:${port}/search/status`);
    assert.equal((await check()).status, 200);
    assert.deepEqual(paths.splice(0), ['/mobile/status']);
    for (const legacyCode of [200, 404]) {
      code = legacyCode;
      body = null;
      assert.equal((await check()).status, 200);
      assert.deepEqual(paths.splice(0), ['/mobile/status', '/contains/test']);
    }
    for (const invalidCode of [200, 503]) {
      code = invalidCode;
      body = {};
      assert.equal((await check()).status, 502);
      assert.deepEqual(paths.splice(0), ['/mobile/status']);
    }
  } finally {
    globalThis.fetch = originalFetch;
    await new Promise<void>((resolve) => server.close(() => resolve()));
  }
});

test('scoped proxy posts exact deduplicated IDs, handles empty scope, and fails closed', async () => {
  const app = express();
  app.use(express.json({ limit: '64mb' }));
  app.use('/search', messageSearchRouter);
  const server = app.listen(0, '127.0.0.1');
  await new Promise<void>((resolve) => server.once('listening', resolve));
  const { port } = server.address() as { port: number };
  const originalFetch = globalThis.fetch;
  const upstream: Array<{ url: string; body: Record<string, unknown>; method: string | undefined }> = [];
  let wrongScope = false;
  globalThis.fetch = async (input, options) => {
    if (new URL(String(input)).port === String(port)) return originalFetch(input, options);
    upstream.push({ url: String(input), body: JSON.parse(String(options?.body)), method: options?.method });
    return new Response(JSON.stringify([{ Id: wrongScope ? 99 : 20, Page: 0, Correctness: 1, MatchScore: 100, Rect: [0, 0, 10, 10] }]));
  };
  const post = (body: unknown) => fetch(`http://127.0.0.1:${port}/search/scoped`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
  });
  try {
    for (const mode of ['contains', 'similar']) {
      const response = await post({ q: 'needle', ids: [20, 10, 20], mode, limit: 1 });
      assert.equal(response.status, 200);
      assert.equal((await response.json()).results[0].articleId, 20);
      const request = upstream.at(-1)!;
      assert.equal(new URL(request.url).pathname, mode === 'similar' ? '/wsimilar/' : '/wcontains/');
      assert.equal(request.method, 'POST');
      assert.deepEqual(request.body, { query: 'needle', ids: [10, 20], limit: 1 });
    }
    const calls = upstream.length;
    assert.deepEqual(await (await post({ q: 'needle', ids: [] })).json(), { query: 'needle', mode: 'contains', total: 0, results: [] });
    for (const ids of [undefined, null, ['20'], [-1], [1.5], [4294967296]]) {
      assert.equal((await post({ q: 'needle', ids })).status, 400);
    }
    assert.equal((await post({ q: 'needle', ids: [20], mode: 'lcs' })).status, 400);
    assert.equal(upstream.length, calls);
    wrongScope = true;
    assert.equal((await post({ q: 'needle', ids: [20] })).status, 502);
    wrongScope = false;
    const largeIds = [20, ...Array.from({ length: 150_000 }, (_, i) => 1_000_000 + i)];
    assert.equal((await post({ q: 'needle', ids: largeIds })).status, 200);
    assert.equal((upstream.at(-1)!.body.ids as number[]).length, largeIds.length);
  } finally {
    globalThis.fetch = originalFetch;
    await new Promise<void>((resolve) => server.close(() => resolve()));
  }
});

test('proxy passes bounds to FSCM and rejects invalid ranges before fetching', async () => {
  const app = express();
  app.use('/search', messageSearchRouter);
  const server = app.listen(0, '127.0.0.1');
  await new Promise<void>((resolve) => server.once('listening', resolve));
  const address = server.address() as { port: number };
  const originalFetch = globalThis.fetch;
  const upstream: URL[] = [];
  globalThis.fetch = async (input, options) => {
    const url = new URL(String(input));
    if (url.port === String(address.port)) return originalFetch(input, options);
    upstream.push(url);
    return new Response('[]', { headers: { 'Content-Type': 'application/json' } });
  };
  try {
    const base = `http://127.0.0.1:${address.port}/search?q=test`;
    const response = await fetch(`${base}&idMin=4031374&idMax=4170232&limit=25`);
    assert.equal(response.status, 200);
    assert.equal(upstream[0].searchParams.get('id_min'), '4031374');
    assert.equal(upstream[0].searchParams.get('id_max'), '4170232');
    assert.equal(upstream[0].searchParams.get('limit'), '25');
    for (const query of ['idMin=20&idMax=10', 'idMin=abc', 'idMax=4294967296', 'from=2025-02-30']) {
      assert.equal((await fetch(`${base}&${query}`)).status, 400);
    }
    assert.equal(upstream.length, 1);
    assert.deepEqual(await (await fetch(`${base}&articleId=10&idMin=20`)).json(), {
      query: 'test', mode: 'contains', total: 0, results: [],
    });
    assert.equal(upstream.length, 1);
    const unrestricted = new URL(buildFscmSearchUrl('http://localhost:12332', 'similar', 'a b'));
    assert.equal(unrestricted.searchParams.has('id_min'), false);
  } finally {
    globalThis.fetch = originalFetch;
    await new Promise<void>((resolve, reject) => server.close((error) => error ? reject(error) : resolve()));
  }
});

test('recommendations forward only ranking inputs and require usable page evidence', async () => {
  const app = express();
  app.use(express.json());
  app.use('/search', messageSearchRouter);
  const server = app.listen(0, '127.0.0.1');
  await new Promise<void>(resolve => server.once('listening', resolve));
  const { port } = server.address() as { port: number };
  const original = globalThis.fetch;
  const input = {
    ids: [3, 5], excludeIds: [10], method: 'distinctive', nearby: true,
    minMatches: 1, offset: 0, limit: 12, adjustments: [{ text: '기다려줘', weight: 2, required: true }],
  };
  const match = { term: 0, text: '기다려 줘', page: 4, correctness: 0.98, rect: [5, 8, 15, 25] };
  const work = { articleId: 9, score: 100, matches: [match] };
  const result = {
    corpusSize: 100, missingIds: [], seedGroups: 2, reused: false, elapsedMs: 4.2, total: 1,
    terms: [{ text: '기다려줘', seedCount: 2, groupCount: 2, workCount: 3, importance: 10 }],
    results: [work],
  };
  let status = 200;
  let calls = 0;
  let dialogueMode = false;
  const sceneInput = { ...input, dialogue: '내일 만나' as string | string[], ids: [] };
  globalThis.fetch = async (url, init) => {
    calls++;
    assert.equal(new URL(String(url)).pathname, '/recommend');
    assert.equal(init?.method, 'POST');
    assert.equal(init?.redirect, 'error');
    assert.deepEqual(JSON.parse(String(init?.body)), dialogueMode ? sceneInput : input);
    return new Response(JSON.stringify(dialogueMode
      ? { ...result, scenes: [{ articleId: 5, page: 4 }], dialogueCount: 1 } : result), { status });
  };
  const send = (patch: object = {}) => original('http://127.0.0.1:' + port + '/search/recommend', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ ...input, ...patch }),
  });
  try {
    for (const patch of [
      { ids: [] }, { ids: [0] }, { ids: Array(65).fill(1) }, { limit: 61 }, { method: 'bogus' },
      { dialogue: [] }, { dialogue: ['내일 만나', 42] }, { dialogue: Array(9).fill('안녕') },
      { dialogue: '  ' }, { dialogue: 4 }, { dialogue: '가'.repeat(101) }, { dialogue: '내일 만나', ids: Array(64).fill(1) },
      { minMatches: 0 }, { offset: -1 }, { nearby: 1 }, { excludeIds: ['4'] }, { baseUrl: 'file:///tmp' },
      { adjustments: [{ ...input.adjustments[0], weight: 0 }] }, { adjustments: [...input.adjustments, ...input.adjustments] },
    ]) assert.equal((await send(patch)).status, 400);
    assert.equal(calls, 0);
    const response = await send({ baseUrl: 'http://127.0.0.1:12332', groupName: 'private',
      adjustments: [{ ...input.adjustments[0], extra: 'private' }] });
    assert.equal(response.status, 200);
    assert.deepEqual(await response.json(), result);
    dialogueMode = true;
    assert.equal((await send(sceneInput)).status, 200);
    sceneInput.dialogue = ['내일 만나', '여기서'];
    assert.equal((await send(sceneInput)).status, 200);
    result.results = [{ ...work, articleId: 5 }];
    assert.equal((await send(sceneInput)).status, 502);
    dialogueMode = false;
    for (const bad of [{ articleId: 3 }, { articleId: 10 }, { matches: [] },
      { matches: [{ ...match, term: 1 }] }, { matches: [{ ...match, rect: [] }] }]) {
      result.results = [{ ...work, ...bad }];
      assert.equal((await send()).status, 502);
    }
    for (const [code, expected] of [[404, 501], [501, 501], [413, 413], [500, 502]]) {
      status = code;
      assert.equal((await send()).status, expected);
    }
  } finally {
    globalThis.fetch = original;
    await new Promise<void>(resolve => server.close(() => resolve()));
  }
});

test('recommendation dialogue history is separate, counted, and searchable', async () => {
  const previous = process.env.USER_DB_PATH;
  process.env.USER_DB_PATH = ':memory:';
  const app = express();
  app.use(express.json(), messageSearchRouter);
  const server = app.listen(0, '127.0.0.1');
  await new Promise<void>(resolve => server.once('listening', resolve));
  const { port } = server.address() as { port: number };
  const base = 'http://127.0.0.1:' + port;
  const post = (path: string, query: string) => fetch(base + path, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ query }),
  });
  const history = async (path: string) => (await (await fetch(base + path)).json()).items;
  const path = '/recommend/history';
  try {
    assert.equal((await post('/history', '산책 가자')).status, 200);
    assert.equal((await post(path, '1234')).status, 400);
    assert.deepEqual(await history(path), []);
    for (const query of ['산책 가자', '안녕하세요', ' 산책 가자 ']) {
      assert.equal((await post(path, query)).status, 200);
    }
    const items = await history(path + '?q=산책');
    assert.equal(items.length, 1);
    assert.equal(items[0].query, '산책 가자');
    assert.equal(items[0].searchCount, 2);
    assert.ok(Date.parse(items[0].lastSearchedAt));
    assert.equal((await history(path)).length, 2);
    assert.equal((await history('/history'))[0].searchCount, 1);
    assert.deepEqual(await history('/history?q=안녕'), []);
  } finally {
    if (previous === undefined) delete process.env.USER_DB_PATH;
    else process.env.USER_DB_PATH = previous;
    await new Promise<void>(resolve => server.close(() => resolve()));
  }
});
