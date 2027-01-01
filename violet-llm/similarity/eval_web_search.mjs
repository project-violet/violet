// Read a JSON array of bookmark IDs (or Violet bookmark records) from stdin.
// Only print aggregate counts. No personal data is written to the index.
import { readFileSync } from 'node:fs';
import { filters, openTagMap, closeTagMap } from '../../violet-web/packages/backend/dist/services/tag-map.js';
import { hasSearch, searchMap } from '../../violet-web/packages/backend/dist/services/tag-search.js';

const bookmarks = [...new Set(JSON.parse(readFileSync(0, 'utf8'))
  .map(record => Number(record?.Article ?? record))
  .filter(id => Number.isSafeInteger(id) && id > 0))];
if (bookmarks.length < 5) throw new Error('Need at least five unique bookmarks');

let seed = 401;
for (let i = bookmarks.length - 1; i > 0; i--) {
  seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0;
  const j = seed % (i + 1);
  [bookmarks[i], bookmarks[j]] = [bookmarks[j], bookmarks[i]];
}
const db = openTagMap();
try {
  if (!db || !hasSearch(db)) throw new Error('Missing tag map or matching search index');
  const { groups } = JSON.parse(db.prepare('SELECT payload FROM atlas WHERE id=1').pluck().get());
  const filter = filters({ language: 'all', excluded: [] });
  const hits = { similar: new Set(), personal: new Set() };
  const outcomes = { similar: 0, tied: 0, personal: 0 };
  for (let fold = 0; fold < 5; fold++) {
    const held = new Set(bookmarks.filter((_, i) => i % 5 === fold));
    const train = bookmarks.filter(id => !held.has(id));
    for (let group = 0; group < groups.length; group++) {
      function count(sort) {
        const page = searchMap(db, {
          tags: [], groups: [group], match: 'any', language: 'all', exclude: [],
          sort, hideSaved: true, bookmarks: train, offset: 0,
        }, filter);
        let n = 0;
        for (const { article } of page.items) {
          if (!held.has(article.Id)) continue;
          hits[sort].add(article.Id);
          n++;
        }
        return n;
      }
      const delta = count('personal') - count('similar');
      outcomes[delta > 0 ? 'personal' : delta < 0 ? 'similar' : 'tied']++;
    }
  }
  console.log(JSON.stringify({
    bookmarks: bookmarks.length, folds: 5, groups: groups.length, k: 24,
    uniqueHits: { similar: hits.similar.size, personal: hits.personal.size }, outcomes,
  }));
} finally {
  closeTagMap();
}
