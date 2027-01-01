import type { MapQuery, TagAtlas } from '@violet-web/shared';

const fold = (value: string) => value.normalize('NFKC').toLowerCase().replace(/\s/g, '');
export interface Match {
  id: number;
  label: string;
  kind: 'tag' | 'group';
}

export function makeTagLookup(atlas: TagAtlas) {
  const tags = new Map(atlas.aliases);
  let total = 0;
  atlas.points.forEach((point, id) => {
    if (point) {
      tags.set(point[0], id);
      total++;
    }
  });
  return {
    total,
    resolve(name: string | null) {
      const id = name ? tags.get(name) : undefined;
      return id !== undefined && atlas.points[id] ? id : undefined;
    },
  };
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

export function readSelection(params: URLSearchParams, atlas: TagAtlas, resolve: ReturnType<typeof makeTagLookup>['resolve']) {
  const tags = params.getAll('tag').map(resolve).filter((id): id is number => id !== undefined);
  const groups = params.getAll('group').filter(v => /^\d+$/.test(v)).map(Number).filter(id => atlas.groups[id]?.members.length);
  const sort = params.get('sort');
  return {
    tags: [...new Set(tags)],
    groups: [...new Set(groups)],
    match: params.get('match') === 'all' ? 'all' : 'any',
    sort: sort === 'personal' || sort === 'latest' ? sort : 'similar',
    hideSaved: params.get('hideSaved') === '1',
  } satisfies MapQuery;
}

export function writeSelection(params: URLSearchParams, atlas: TagAtlas, q: MapQuery) {
  const next = new URLSearchParams(params);
  for (const key of ['work', 'tag', 'group', 'match', 'sort', 'hideSaved']) next.delete(key);
  q.tags.forEach(id => next.append('tag', atlas.points[id]![0]));
  q.groups.forEach(id => next.append('group', String(id)));
  if (q.tags.length || q.groups.length || params.get('artist')) {
    if (q.match === 'all') next.set('match', 'all');
    if (q.sort !== 'similar') next.set('sort', q.sort);
    if (q.hideSaved) next.set('hideSaved', '1');
  }
  return next;
}

export function toggleId(ids: number[], id: number) {
  return ids.includes(id) ? ids.filter(other => other !== id) : [...ids, id];
}
