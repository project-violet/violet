import assert from 'node:assert/strict';
import { test } from 'node:test';
import type { TagAtlas } from '@violet-web/shared';
import { makeIndex } from './model';

const lookup = makeIndex({
  initial: 0,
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
} satisfies TagAtlas);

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
