import type { BookmarkTagCounts, TagAtlas } from '@violet-web/shared';

export async function countBookmarks(
  bookmarks: { Article: string }[],
  fetchCounts: (ids: number[]) => Promise<BookmarkTagCounts>,
) {
  const ids = [...new Set(bookmarks.map(({ Article }) => Number(Article))
    .filter((id) => Number.isSafeInteger(id) && id > 0 && id <= 0xffffffff))];
  const counts = new Map<number, number>();
  let matched = 0;
  let population = 0;
  // Dedupe before chunking. Each entry in assignment is unique per work and tag.
  for (let i = 0; i < ids.length; i += 4096) {
    const batch = await fetchCounts(ids.slice(i, i + 4096));
    if (i && batch.population !== population) throw new Error('OCR snapshot changed during lookup');
    population = batch.population;
    matched += batch.matched;
    for (const [tag, n] of batch.counts) counts.set(tag, (counts.get(tag) ?? 0) + n);
  }
  return { total: ids.length, population, matched, counts };
}

export function buildTaste(atlas: TagAtlas, data: Awaited<ReturnType<typeof countBookmarks>>, artist = false) {
  const { counts, matched, population, total } = data;
  if (!matched || !counts.size) return null;
  const tags = atlas.points.map((point, id) => {
    const n = counts.get(id) ?? 0;
    const lift = point?.[1] ? (n / matched) / (point[1] / population) : 0;
    // The label always reports the unadjusted ratio. Give isolated observations
    // less visual weight than repeated ones, even for very rare tags.
    const band = !n ? 0 : lift < 1 ? 1 : lift < 2 ? 2 : lift < 4 ? 3 : 4;
    return { n, lift, band, radius: n ? 0.8 + 0.88 * Math.log10(1 + n) : 0.68 };
  });
  const groups = atlas.groups.map(({ members }) => {
    let observed = 0, expected = 0;
    for (const id of members) {
      observed += tags[id].n;
      expected += (atlas.points[id]?.[1] ?? 0) * matched / population;
    }
    // Group emphasis uses tag occurrences across works. Shrink small groups
    // towards the corpus average rather than highlighting singletons.
    return observed ? (observed + 5) / (expected + 5) : 0;
  });
  const order = groups.map((_, i) => i).sort((a, b) => groups[b] - groups[a]);
  // Keep the overview readable even when most groups exceed the corpus average.
  const ranks = groups.map(() => 0);
  const highlights = order.slice(0, 8).filter(id => groups[id] > 1).map((id, i) => {
    const group = atlas.groups[id];
    const anchor = atlas.rings.find(r => r.group === id)?.tag ?? group.members[0];
    ranks[id] = i + 1;
    return { id, name: group.short || group.name || atlas.points[anchor]![0] };
  });
  const score = (i: number) => {
    const { n, lift } = tags[i];
    if (!artist) return Math.log1p(n) * Math.log1p(lift);
    // Smooth observed vs expected counts before ranking, keeping displayed ratios raw.
    const expected = atlas.points[i]![1] * matched / population;
    return Math.sqrt(n) * Math.log1p((n + 1) / (expected + 1));
  };
  const priority = [...counts.keys()].filter((id) => atlas.points[id]).sort((a, b) => score(b) - score(a));
  if (!priority.length) return null;
  return { total, population, matched, tags, groups, order, ranks, highlights, priority, artist };
}

export type Taste = NonNullable<ReturnType<typeof buildTaste>>;
