import assert from 'node:assert/strict';
import { test } from 'node:test';
import type { TagAtlas } from '@violet-web/shared';
import { makeIndex, makeTagLookup, readSelection, toggleId, writeSelection } from './model';
import { artistMatches, compareProfiles } from './artists';
import { buildTaste, countBookmarks } from './taste';

const atlas = {
  points: [['야구', 12, 0, 0, 0], null, ['야구부', 20, 0, 1, 1]],
  aliases: [
    ['Baseball', 0],
    ['야구 경기', 0],
  ],
  groups: [
    {
      name: '스포츠와 훈련',
      short: '스포츠',
      members: [2, 0],
      description: null,
      examples: '',
      hue: 0,
      similar: [],
    },
  ],
  rings: [],
} satisfies TagAtlas;
const lookup = makeIndex(atlas);

test('mixed selection deduplicates aliases, preserves zero IDs, removes invalid entries and survives a URL round trip', () => {
  const params = new URLSearchParams('taste=1&work=123&tag=Baseball&tag=야구&tag=missing&tag=야구부&group=0&group=0&group=99&group=-1&match=all&sort=personal&hideSaved=1');
  const { resolve } = makeTagLookup(atlas);
  const q = readSelection(params, atlas, resolve);
  assert.deepEqual(q, { tags: [0, 2], groups: [0], match: 'all', sort: 'personal', hideSaved: true });
  const next = writeSelection(params, atlas, q);
  assert.equal(next.has('work'), false);
  assert.deepEqual(readSelection(next, atlas, resolve), q);
  assert.deepEqual(toggleId(q.tags, 0), [2]);
  assert.deepEqual(toggleId([], 0), [0]);
  assert.equal(writeSelection(next, atlas, { ...q, tags: [], groups: [] }).toString(), 'taste=1');
});

test('only explicit tag links select a tag, even with a legacy default in the atlas', () => {
  const legacy = { ...atlas, initial: 0 };
  const { resolve } = makeTagLookup(legacy);
  for (const value of [null, '', 'missing']) assert.equal(resolve(value), undefined);
  assert.equal(resolve('야구'), 0);
  assert.equal(resolve('Baseball'), 0);
  assert.equal(resolve('야구부'), 2);
});

test('taste normalizes by matched works and keeps zeroes separate from underrepresentation', async () => {
  const data = await countBookmarks(['1', '001', '2', '3', 'bad'].map(Article => ({ Article })), async ids => {
    assert.deepEqual(ids, [1, 2, 3]);
    return { population: 120, matched: 2, counts: [[0, 1]] };
  });
  const taste = buildTaste(atlas, data)!;
  assert.equal(taste.total, 3);
  assert.equal(taste.tags[0].lift, 5);
  assert.equal(taste.tags[0].band, 4);
  assert.equal(taste.tags[2].band, 0);
  assert.equal(buildTaste(atlas, { ...data, matched: 0 }), null);
  assert.equal(buildTaste(atlas, { ...data, counts: new Map() }), null);
  assert.equal(buildTaste(atlas, { ...data, counts: new Map([[1, 1]]) }), null);
});

test('taste color thresholds use relative shares even when a tag is common', () => {
  for (const [n, band] of [[0, 0], [1, 1], [2, 2], [4, 3], [8, 4]]) {
    const taste = buildTaste(atlas, {
      matched: 20, total: 25, population: 120, counts: new Map([[0, n], [2, 1]]),
    })!;
    assert.equal(taste.tags[0].band, band);
    assert.equal(taste.tags[0].lift, n / 2);
  }
});

test('only the eight most overrepresented groups receive rank badges', () => {
  const ids = Array.from({ length: 11 }, (_, i) => i);
  const map: TagAtlas = {
    ...atlas,
    groups: ids.map(i => ({ ...atlas.groups[0], members: [i] })),
    points: ids.map(i => [String(i), 20, i, 0, 0]),
  };
  const data = { matched: 20, total: 20, population: 200 };
  const taste = buildTaste(map, { ...data, counts: new Map(ids.map(i => [i, i + 1])) })!;
  assert.deepEqual(taste.ranks, [0, 0, 0, 8, 7, 6, 5, 4, 3, 2, 1]);
  assert.deepEqual(taste.highlights.map(({ id }) => taste.ranks[id]), [1, 2, 3, 4, 5, 6, 7, 8]);
  const sparse = buildTaste(map, { ...data, counts: new Map([[0, 1], [1, 2], [2, 3]]) })!;
  assert.deepEqual(sparse.ranks.slice(0, 3), [0, 0, 1]);
  assert.equal(sparse.ranks.filter(Boolean).length, 1);
  assert.deepEqual(sparse.highlights, [{ id: 2, name: '스포츠' }]);
});

test('group list and map share the same label even for groups without a short name', () => {
  const group = { ...atlas.groups[0], short: null };
  const data = { matched: 10, total: 10, population: 120, counts: new Map([[0, 8]]) };
  assert.deepEqual(buildTaste({ ...atlas, groups: [group] }, data)!.highlights, [{ id: 0, name: group.name }]);
  const map = { ...atlas, groups: [{ ...group, name: null }], rings: [{ group: 0, tag: 0, count: 2, loop: [] }] };
  assert.deepEqual(buildTaste(map, data)!.highlights, [{ id: 0, name: '야구' }]);
  assert.deepEqual(buildTaste(map, { ...data, counts: new Map([[0, 1]]) })!.highlights, []);
});

test('taste merges counts across batches without double counting a work in two groups', async () => {
  const rows = Array.from({ length: 4097 }, (_, i) => ({ Article: String(i + 1) }));
  const data = await countBookmarks([...rows, rows[0]], async ids => ({
    matched: ids.length, population: 5000, counts: [[0, 1]],
  }));
  assert.equal(data.matched, 4097);
  assert.equal(data.counts.get(0), 2);
  assert.equal(buildTaste(atlas, data)!.tags[0].band, 1);
});

test('exact tag outranks frequent prefix and duplicate alias', () => {
  assert.deepEqual(
    lookup('야 구').map((hit) => hit.id),
    [0, 2],
  );
  assert.equal(lookup('ＢＡＳＥＢＡＬＬ')[0].id, 0);
  assert.deepEqual(lookup(' '), []);
});
test('cluster names and short forms resolve to a single representative', () => {
  assert.deepEqual(
    lookup('스포츠').map((hit) => [hit.id, hit.kind]),
    [[2, 'group']],
  );
});

test('artist lookup prefers the exact byline, supports spaced aliases and excludes the active artist', () => {
  const rows = ['baseballs','base ball','baseball team'].map(name => ({ name, count: 1 }));
  assert.equal(artistMatches(rows, 'ＢＡＳＥ_ball')[0].name, 'base ball');
  assert.deepEqual(artistMatches(rows, 'ball', 'base ball').map(a => a.name), ['baseballs','baseball team']);
});

test('artist ranking shrinks isolated tags while preserving observed proportions and common tags', () => {
  const data = { matched: 5, total: 5, population: 10000 };
  const map: TagAtlas = { ...atlas, points: [['A', 1, 0, 0, 0], null, ['B', 1200, 0, 1, 1]] };
  const a = buildTaste(map, { ...data, counts: new Map([[0,1],[2,4]]) }, true)!;
  const b = buildTaste(map, { ...data, counts: new Map([[2,4]]) })!;
  assert.deepEqual(a.priority, [2,0]);
  assert.equal(a.tags[0].lift, 2000);
  assert.deepEqual(compareProfiles(a,b).common, [2]);
  assert.deepEqual(compareProfiles(a,b).gaps, [0]);
});

test('artist result tabs keep filters and period even without a selected tag', () => {
  const params = new URLSearchParams('artist=a&view=similar&year=2025');
  const query = readSelection(params, atlas, makeTagLookup(atlas).resolve);
  const next = writeSelection(params, atlas, { ...query, hideSaved:true, sort:'personal' });
  assert.equal(next.toString(), 'artist=a&view=similar&year=2025&sort=personal&hideSaved=1');
  const withTag = writeSelection(next, atlas, { ...query, tags:[0] });
  assert.equal(withTag.get('view'), 'similar');
  assert.equal(withTag.get('tag'), '야구');
});
