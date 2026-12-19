import assert from 'node:assert/strict';
import { test } from 'node:test';
import { api } from './client.js';
import { messageSearch, recommendWorks } from './message-search.js';

test('recommendations send example IDs and filters to the web proxy and support cancellation', async () => {
  const original = api.defaults.adapter;
  const controller = new AbortController();
  const baseUrl = 'http://127.0.0.1:12332';
  const input = {
    ids: [2, 4], excludeIds: [1], method: 'coverage' as const, nearby: true,
    adjustments: [{ text: '기다려줘', weight: 2, required: true }], minMatches: 2, offset: 12, limit: 12,
  };
  const data = { corpusSize: 20, missingIds: [4], seedGroups: 1, terms: [], total: 0,
    results: [], reused: false, elapsedMs: 1 };
  let calls = 0;
  api.defaults.adapter = async config => {
    calls++;
    assert.equal(config.method, 'post');
    assert.equal(config.url, '/message-search/recommend');
    assert.equal(config.signal, controller.signal);
    assert.deepEqual(JSON.parse(config.data), { ...input, baseUrl });
    return { config, status: 200, statusText: 'OK', headers: {}, data };
  };
  try {
    assert.deepEqual(await recommendWorks(input, baseUrl, controller.signal), data);
    controller.abort();
    await assert.rejects(recommendWorks(input, baseUrl, controller.signal), { code: 'ERR_CANCELED' });
    assert.equal(calls, 1);
  } finally { api.defaults.adapter = original; }
});

test('requires backend acknowledgement of work conditions instead of displaying global results', async () => {
  const original = api.defaults.adapter;
  let supported = false;
  api.defaults.adapter = async (config) => {
    assert.equal(config.params.articleQuery, 'lang:korean');
    return { config, status: 200, statusText: 'OK', headers: {},
      data: { query: 'needle', mode: 'contains', results: [], total: 0,
        ...(supported ? { articleQuery: 'lang:korean' } : {}) } };
  };
  try {
    await assert.rejects(messageSearch('needle', 'contains', 100, undefined, undefined, { articleQuery: 'lang:korean' }),
      (error: unknown) => (error as { code?: string }).code === 'FILTER_UNSUPPORTED');
    supported = true;
    assert.equal((await messageSearch('needle', 'contains', 100, undefined, undefined, { articleQuery: 'lang:korean' })).articleQuery, 'lang:korean');
  } finally { api.defaults.adapter = original; }
});
