import type { TagAtlas } from '@violet-web/shared';

const fold = (value: string) => value.normalize('NFKC').toLowerCase().replace(/\s/g, '');
export interface Match {
  id: number;
  label: string;
  kind: 'tag' | 'group';
}

export function makeIndex(atlas: TagAtlas) {
  const items: (Match & { key: string; size: number })[] = [];
  atlas.points.forEach((p, id) => {
    if (p) items.push({ id, label: p[0], key: fold(p[0]), size: p[1], kind: 'tag' });
  });
  for (const [word, id] of atlas.aliases) {
    const p = atlas.points[id]!;
    items.push({ id, label: word + ' → ' + p[0], key: fold(word), size: p[1], kind: 'tag' });
  }
  for (const g of atlas.groups) {
    if (!g.name) continue;
    for (const word of new Set([g.name, g.short || g.name])) {
      items.push({ id: g.members[0], label: g.name, key: fold(word), kind: 'group', size: g.members.length });
    }
  }
  return (query: string): Match[] => {
    const q = fold(query);
    if (!q) return [];
    const score = (v: (typeof items)[number]) =>
      (v.key === q ? 4 : v.key.startsWith(q) ? 2 : 0) + (v.kind === 'tag' ? 1 : 0);
    const seen = new Set<string>();
    const result: Match[] = [];
    const matches = items
      .filter((v) => v.key.includes(q))
      .sort((a, b) => score(b) - score(a) || b.size - a.size);
    for (const match of matches) {
      const key = match.kind + match.id;
      if (seen.has(key)) continue;
      result.push(match);
      seen.add(key);
      if (result.length === 7) break;
    }
    return result;
  };
}
