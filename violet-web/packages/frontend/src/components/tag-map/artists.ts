import type { ArtistEntry, ArtistResult, TagAtlas } from '@violet-web/shared';
import { buildTaste, type Taste } from './taste';

export function artistTaste(atlas: TagAtlas, profile?: ArtistResult['profile']) {
  return profile ? buildTaste(atlas, {
    total: profile.matched, matched: profile.matched, population: profile.population, counts: new Map(profile.counts),
  }, true) : null;
}

const fold = (s: string) => s.normalize('NFKC').toLowerCase().replace(/[\s_]+/g, '');

export function artistMatches(directory: ArtistEntry[], input: string, except?: string) {
  const q = fold(input);
  const candidates = directory.filter(a => a.name !== except && (!q || fold(a.name).includes(q)));
  if (q) {
    const score = (a: ArtistEntry) => fold(a.name) === q ? 2 : +fold(a.name).startsWith(q);
    candidates.sort((a, b) => score(b) - score(a));
  }
  return candidates.slice(0, 12);
}

export function compareProfiles(a: Taste, b: Taste) {
  const ids = [...new Set([...a.priority, ...b.priority])];
  const delta = (id: number) => a.tags[id].n / a.matched - b.tags[id].n / b.matched;
  // Rank agreement by both profiles' distinctive tags, not total corpus frequency.
  const positions = new Map(b.priority.map((id, rank) => [id, rank]));
  const common = a.priority.flatMap((id, rank) => {
    const other = positions.get(id);
    return other === undefined ? [] : [{ id, score: rank + other }];
  }).sort((x, y) => x.score - y.score).slice(0, 8).map(row => row.id);
  const gaps = ids.filter(id => delta(id) !== 0)
    .sort((x, y) => Math.abs(delta(y)) - Math.abs(delta(x))).slice(0, 8);
  return { common, gaps, a, b };
}
