import { createHash } from 'node:crypto';
import type Database from 'better-sqlite3';
import type { Article, MapSearchPage, MapSearchRequest, TagAtlas } from '@violet-web/shared';

export type ArtistSearch = { ids: Set<number> } | { scores: Float64Array; shared: number[] };

interface Index {
  atlas: TagAtlas;
  ids: Uint32Array;
  positions: Map<number, number>;
  postings: Uint32Array;
  offsets: Uint32Array;
  idf: Float32Array;
  invNorm: Float32Array;
  projection: Float32Array;
  dense: Float32Array;
  dim: number;
}

interface Snapshot {
  atlas: TagAtlas;
  works: number;
  dimensions: number;
  index?: Index;
}
const snapshots = new WeakMap<Database.Database, Snapshot>();

export function attachSearch(db: Database.Database, path: string) {
  try {
    db.prepare('ATTACH DATABASE ? AS discovery').run(path);
    if (db.pragma('discovery.user_version', { simple: true }) !== 1) return;
    const meta = db.prepare('SELECT * FROM discovery.metadata').get() as Snapshot & { digest: string };
    const payload = db.prepare('SELECT payload FROM main.atlas WHERE id=1').pluck().get() as string;
    if (createHash('sha256').update(payload).digest('hex') !== meta.digest) return;
    const atlas = JSON.parse(payload) as TagAtlas;
    if (!atlas.points?.length || !atlas.groups?.length || !meta.works || !meta.dimensions) return;
    snapshots.set(db, { atlas, works: meta.works, dimensions: meta.dimensions });
  } catch {
    // An old installation can still use the single-tag map.
  }
}

export function hasSearch(db: Database.Database) {
  return snapshots.has(db);
}

function loadIndex(db: Database.Database, { atlas, works, dimensions: dim }: Snapshot): Index {
  const read = db.prepare('SELECT data FROM discovery.arrays WHERE name=?').pluck();
  function bytes(name: string, length: number) {
    const b = read.get(name) as Buffer;
    if (!b || b.byteLength !== 4 * length) throw new Error('Inconsistent tag search index: ' + name);
    return b.byteOffset % 4 ? Uint8Array.from(b) : b;
  }
  function floats(name: string, length: number) {
    const b = bytes(name, length);
    return new Float32Array(b.buffer, b.byteOffset, length);
  }
  function ints(name: string, length: number) {
    const b = bytes(name, length);
    return new Uint32Array(b.buffer, b.byteOffset, length);
  }
  const m = atlas.points.length;
  const offsets = new Uint32Array(m + 1);
  for (let t = 0; t < m; t++) offsets[t + 1] = offsets[t] + (atlas.points[t]?.[1] ?? 0);
  const ids = ints('ids', works);
  const positions = new Map<number, number>();
  ids.forEach((id, i) => positions.set(id, i));
  return {
    atlas, ids, positions, dim, offsets, postings: ints('postings', offsets[m]),
    idf: floats('idf', m), invNorm: floats('inv_norm', works),
    projection: floats('projection', m * dim), dense: floats('dense', works * dim),
  };
}

export function mapIndex(db: Database.Database) {
  const snapshot = snapshots.get(db);
  if (!snapshot) throw new Error('Missing search snapshot');
  return snapshot.index ??= loadIndex(db, snapshot);
}

export function normalize(v: Float64Array) {
  let norm = 0;
  for (const x of v) norm += x * x;
  if (!norm) return false;
  const scale = 1 / Math.sqrt(norm);
  for (let i = 0; i < v.length; i++) v[i] *= scale;
  return true;
}

function accumulate(target: Float64Array, matrix: Float32Array, row: number) {
  const start = row * target.length;
  for (let k = 0; k < target.length; k++) target[k] += matrix[start + k];
}

function cosine(query: Float64Array, matrix: Float32Array, row: number) {
  let dot = 0;
  const start = row * query.length;
  for (let k = 0; k < query.length; k++) dot += query[k] * matrix[start + k];
  return Math.min(1, Math.max(0, dot));
}

// Explicit tags and whole clusters are equally weighted clauses. Within a
// cluster, several matching tags increase the cosine but count only once for AND.
function compute(index: Index, req: MapSearchRequest, scope?: ArtistSearch) {
  const { atlas, ids, offsets, postings, idf, invNorm, projection, dense, dim } = index;
  const sparse = new Float64Array(idf.length);
  const query = new Float64Array(dim);
  const terms = [...req.tags.map(t => [t]), ...req.groups.map(g => atlas.groups[g].members)];
  const seen = new Uint32Array(ids.length);
  const matched = new Uint32Array(ids.length);
  const direct = new Float64Array(ids.length);
  for (let c = 0; c < terms.length; c++) {
    const members = terms[c];
    const weight = 1 / Math.sqrt(members.length);
    const center = new Float64Array(dim);
    for (const t of members) {
      sparse[t] += weight;
      accumulate(center, projection, t);
      for (let j = offsets[t]; j < offsets[t + 1]; j++) {
        const row = postings[j];
        if (seen[row] !== c + 1) {
          seen[row] = c + 1;
          matched[row]++;
        }
      }
    }
    normalize(center);
    for (let k = 0; k < dim; k++) query[k] += center[k];
  }
  normalize(query);
  normalize(sparse);
  const evidence: number[] = [];
  for (let t = 0; t < sparse.length; t++) {
    if (!sparse[t]) continue;
    evidence.push(t);
    const weight = sparse[t] * idf[t];
    for (let j = offsets[t]; j < offsets[t + 1]; j++) direct[postings[j]] += weight;
  }
  evidence.sort((a, b) => sparse[b] * idf[b] - sparse[a] * idf[a]);
  const profile = new Float64Array(dim);
  const saved = new Set(req.bookmarks);
  if (req.sort === 'personal') {
    for (const id of saved) {
      const row = index.positions.get(id);
      if (row !== undefined) accumulate(profile, dense, row);
    }
  }
  const personalized = normalize(profile);
  const scores = new Float64Array(ids.length);
  const candidates: number[] = [];
  const required = req.match === 'all' || !terms.length ? terms.length : 1;
  for (let row = 0; row < ids.length; row++) {
    if (scope && ('ids' in scope ? !scope.ids.has(ids[row]) : !scope.scores[row])) continue;
    if (matched[row] < required || (req.hideSaved && saved.has(ids[row]))) continue;
    const similarity = 0.65 * direct[row] * invNorm[row] + 0.35 * cosine(query, dense, row);
    const base = scope && 'scores' in scope ? scope.scores[row] : terms.length ? 0.4 * matched[row] / terms.length + 0.6 * similarity : 0;
    scores[row] = personalized ? 0.75 * base + 0.25 * cosine(profile, dense, row) : base;
    candidates.push(ids[row]);
  }
  return { candidates, scores, matched, evidence: scope && 'shared' in scope ? scope.shared : evidence, personalized };
}

function contains(index: Index, tag: number, row: number) {
  let lo = index.offsets[tag], hi = index.offsets[tag + 1];
  while (lo < hi) {
    const mid = (lo + hi) >>> 1;
    if (index.postings[mid] < row) lo = mid + 1;
    else hi = mid;
  }
  return lo < index.offsets[tag + 1] && index.postings[lo] === row;
}

export function searchMap(db: Database.Database, req: MapSearchRequest, filter: { sql: string; args: string[] }, scope?: ArtistSearch): MapSearchPage | null {
  const snap = snapshots.get(db);
  if (!snap || (!scope && !req.tags.length && !req.groups.length) || req.tags.some(id => !snap.atlas.points[id]) ||
      req.groups.some(id => !snap.atlas.groups[id]?.members.length)) return null;
  const index = mapIndex(db);
  const { candidates, scores, matched, evidence, personalized } = compute(index, req, scope);
  // Artist scopes have already been restricted by the same catalog filters.
  const allowed = scope ? candidates : db.prepare(
    'SELECT a.Id FROM json_each(?) j CROSS JOIN catalog.HitomiColumnModel a WHERE a.Id=j.value AND ' + filter.sql,
  ).pluck().all(JSON.stringify(candidates), ...filter.args) as number[];
  const rows = allowed.map(id => index.positions.get(id)!);
  const latest = (a: number, b: number) => index.ids[b] - index.ids[a];
  const best = (a: number, b: number) => scores[b] - scores[a] || latest(a, b);
  if (scope && 'scores' in scope) {
    // Filter before limiting. Latest reorders the same shortlist, never the entire corpus.
    rows.sort(best);
    rows.length = Math.min(120, rows.length);
    if (req.sort === 'latest') rows.sort(latest);
  } else {
    rows.sort(req.sort === 'latest' ? latest : best);
  }
  const articleById = db.prepare('SELECT * FROM catalog.HitomiColumnModel WHERE Id=?');
  const items = rows.slice(req.offset, req.offset + 24).map(row => {
    const reasons: number[] = [];
    for (const t of evidence) {
      if (contains(index, t, row)) reasons.push(t);
      if (reasons.length === 4) break;
    }
    return {
      article: articleById.get(index.ids[row]) as Article, score: scores[row],
      matched: matched[row], evidence: reasons,
    };
  });
  const last = req.tags.at(-1);
  const links = last === undefined ? [] :
    JSON.parse(db.prepare('SELECT links FROM main.related WHERE tag=?').pluck().get(last) as string);
  const next = req.offset + items.length;
  return { total: rows.length, next: next < rows.length ? next : null, items, links, personalized };
}
