import assert from 'node:assert/strict';
import { test } from 'node:test';
import { initial, readRecommendationUrl, recommendationUrl, type Display } from './recommendation-url';

const display: Display = {
  view: 'compact', width: 350, zoom: false, panel: true, seedsOpen: true,
  selected: { 145: '다녀올게' }, unfolded: [145],
};
const defaults = { view: 'gallery', width: 380, zoom: true } as const;

test('a shared recommendation preserves the request, scene and view across devices', () => {
  const input = {
    ...initial, dialogue: '내일 만나', ids: [42, 7], offset: 60, minMatches: 2, method: 'coverage' as const,
    adjustments: [{ text: '다녀올게', weight: 0.5, required: true }, { text: '산책하자', weight: 0, required: false }],
    excludeIds: [843, 344],
  };
  const { search, hash } = recommendationUrl(input, display);
  assert.equal(new URLSearchParams(search).get('p'), '2');
  assert.deepEqual(readRecommendationUrl(search, hash, defaults), { input, display });
  assert.deepEqual(recommendationUrl(initial, display), { search: '', hash: '' });
});

test('a dialogue link uses dialogue defaults and discards invalid overrides', () => {
  const { input, display } = readRecommendationUrl('?q=안녕&page=-2&min=99&view=bad&width=0&ids=4,4,-5&term=안녕:5&exclude=4,6', '', defaults);
  assert.deepEqual(input, { ...initial, dialogue: '안녕', nearby: true, ids: [4], excludeIds: [6] });
  assert.equal(display.width, 380);
  assert.equal(display.view, 'gallery');
});

test('large exclusion lists survive a copy without bloating the HTTP request', () => {
  const input = { ...initial, ids: [6000], excludeIds: Array.from({ length: 5000 }, (_, i) => i + 1) };
  const { search, hash } = recommendationUrl(input, display);
  assert.ok(search.length < 500);
  assert.deepEqual(readRecommendationUrl('?' + search, '#' + hash, defaults).input, input);
});

test('AND links preserve each phrase, deduplicate whitespace and retain legacy single searches', () => {
  const { input } = readRecommendationUrl('?q=내일+만나&q=내일만나&q=안녕', '', defaults);
  assert.deepEqual(input.dialogue, ['내일 만나', '안녕']);
  assert.equal(readRecommendationUrl('?q=안녕', '', defaults).input.dialogue, '안녕');
  const dialogue = Array.from({ length: 8 }, (_, i) => '가'.repeat(99) + String.fromCharCode(0xac00 + i));
  const url = recommendationUrl({ ...input, dialogue }, display);
  assert.ok(url.search.length < 6000);
  assert.deepEqual(readRecommendationUrl(url.search, '#' + url.hash, defaults).input.dialogue, dialogue);
});

test('pagination keeps old offsets and uses zero-based p for new links', () => {
  const legacy = readRecommendationUrl('?q=내일&page=2', '', defaults);
  assert.equal(legacy.input.offset, 12);
  assert.equal(legacy.input.limit, 12);
  const back = recommendationUrl({ ...legacy.input, offset: 0 }, display);
  assert.equal(readRecommendationUrl(back.search, '', defaults).input.limit, 12);
  const current = readRecommendationUrl('?q=내일&p=1', '', defaults);
  assert.equal(current.input.offset, 30);
  assert.equal(current.input.limit, 30);
  assert.equal(new URLSearchParams(recommendationUrl({ ...current.input, offset: 0 }, display).search).has('p'), false);
});
