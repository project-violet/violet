import type Database from 'better-sqlite3';
import { parsePipeTags, ticksToDate, type ArtistRequest, type ArtistResult, type ArtistScope, type MapTitle } from '@violet-web/shared';
import { filters, bookmarkTagCounts } from './tag-map.js';
import { mapIndex, normalize, type ArtistSearch } from './tag-search.js';

type Index = ReturnType<typeof mapIndex>;
interface Artist {
  name: string;
  works: Map<number, number>; // work ID -> publication year, 0 when unknown
  vector: Float64Array | null;
}
type Directory = Map<string, Artist>;
interface VisibleArtists {
  artists: Directory;
  rows: number[];
}
const caches = new WeakMap<Index, { mean: Float64Array; directories: Map<string, VisibleArtists> }>();
const unknown = new Set(['unknown', 'unknown artist', 'n/a', 'none', 'various', 'various artists', 'multiple artists', 'anonymous']);
const key = (s: string) => s.trim().toLowerCase();

export function bylines(raw: string | null) {
  return new Set(parsePipeTags(raw).map(key).filter(s => !unknown.has(s)));
}

// Older catalog rows use .NET ticks, newer imports have ISO timestamps.
function publishedYear(raw: string | null) {
  if (!raw) return 0;
  const year = /^\d{18}$/.test(raw) ? ticksToDate(BigInt(raw)).getUTCFullYear()
    : /^\d{4}(-|$)/.test(raw) ? Number(raw.slice(0, 4)) : 0;
  return year >= 1900 && year <= 2100 ? year : 0;
}

function sum(index: Index, ids: Iterable<number>) {
  const result = new Float64Array(index.dim);
  let n = 0;
  for (const id of ids) {
    const row = index.positions.get(id);
    if (row === undefined) continue;
    const start = index.dim * row;
    for (let j = 0; j < index.dim; j++) result[j] += index.dense[start + j];
    n++;
  }
  return { result, n };
}

// Remove the background shared by almost every work before comparing SVD centroids.
function profile(index: Index, mean: Float64Array, ids: Iterable<number>) {
  const { result, n } = sum(index, ids);
  for (let j = 0; j < result.length; j++) result[j] -= n * mean[j];
  return normalize(result) ? result : null;
}

function similarity(a: Float64Array, b: Float64Array) {
  let score = 0;
  for (let i = 0; i < a.length; i++) score += a[i] * b[i];
  return Math.min(1, Math.max(-1, score));
}

export function artistDirectory(db: Database.Database, filter: ReturnType<typeof filters>) {
  const index = mapIndex(db);
  let cache = caches.get(index);
  if (!cache) {
    const { result, n } = sum(index, index.ids);
    cache = { mean: result.map(x => x / n), directories: new Map() };
    caches.set(index, cache);
  }
  const cacheKey = JSON.stringify(filter);
  const { mean, directories } = cache;
  let visible = directories.get(cacheKey);
  if (!visible) {
    const artists: Directory = new Map();
    visible = { artists, rows: [] };
    const rows = db.prepare(
      'SELECT a.Id,a.Artists,CAST(a.Published AS TEXT) FROM ocr.work w CROSS JOIN catalog.HitomiColumnModel a ' +
      'WHERE a.Id=w.id AND ' + filter.sql,
    ).raw().iterate(...filter.args) as Iterable<[number, string | null, string | null]>;
    for (const [id, raw, date] of rows) {
      const row = index.positions.get(id);
      if (row === undefined) continue;
      const names = bylines(raw);
      if (!names.size) continue;
      visible.rows.push(row);
      const year = publishedYear(date);
      for (const name of names) {
        let artist = artists.get(name);
        if (!artist) artists.set(name, artist = { name, works: new Map(), vector: null });
        artist.works.set(id, year);
      }
    }
    for (const artist of artists.values()) {
      artist.vector = profile(index, mean, artist.works.keys());
    }
    // Only cache non-personal data. Bound memory across different exclusion lists.
    if (directories.size >= 2) directories.delete(directories.keys().next().value!);
    directories.set(cacheKey, visible);
  }
  return { ...visible, index, mean };
}

function artistIds(artists: Directory, scope: ArtistScope) {
  const artist = artists.get(key(scope.artist ?? ""));
  const ids = new Set<number>();
  artist?.works.forEach((year, id) => {
    if (scope.year === undefined || scope.year === year) ids.add(id);
  });
  return ids;
}

// Build the query from the selected period. Candidate rows already respect the
// catalog filters. Exclude every credit of this artist, even outside the period.
export function artistSearch(db: Database.Database, filter: ReturnType<typeof filters>,
  req: ArtistScope & { similarToArtist?: boolean }): ArtistSearch {
  const { artists, index, mean, rows } = artistDirectory(db, filter);
  const ids = artistIds(artists, req);
  if (!req.similarToArtist) return { ids };
  const artist = artists.get(key(req.artist!));
  const scores = new Float64Array(index.ids.length);
  if (!artist || !ids.size) return { scores, shared: [] };
  const target = req.year === undefined ? artist.vector : profile(index, mean, ids);

  // Average unit TF-IDF vectors so a long work doesn't outweigh a short one.
  const source = new Float64Array(index.idf.length);
  const assignments = db.prepare(
    'SELECT work,tag FROM json_each(?) j CROSS JOIN ocr.assignment a WHERE a.work=j.value',
  ).raw().iterate(JSON.stringify([...ids])) as Iterable<[number, number]>;
  for (const [id, tag] of assignments) {
    if (index.atlas.points[tag]) source[tag] += index.invNorm[index.positions.get(id)!] * index.idf[tag];
  }
  normalize(source);
  const shared: number[] = [];
  for (let tag = 0; tag < source.length; tag++) {
    if (!source[tag]) continue;
    shared.push(tag);
    const contribution = source[tag] * index.idf[tag];
    for (let j = index.offsets[tag]; j < index.offsets[tag + 1]; j++) {
      scores[index.postings[j]] += contribution;
    }
  }
  shared.sort((a, b) => source[b] * index.idf[b] - source[a] * index.idf[a]);
  const ranked = new Float64Array(index.ids.length);
  for (const row of rows) {
    if (!scores[row] || artist.works.has(index.ids[row])) continue;
    const exact = scores[row] * index.invNorm[row];
    if (!target) {
      ranked[row] = exact;
      continue;
    }
    let dot = 0, norm = 0;
    const start = row * index.dim;
    for (let k = 0; k < index.dim; k++) {
      const value = index.dense[start + k] - mean[k];
      dot += value * target[k];
      norm += value * value;
    }
    // Require both a shared tag and a positive centered semantic match.
    if (dot > 0) ranked[row] = 0.65 * exact + 0.35 * dot / Math.sqrt(norm);
  }
  return { scores: ranked, shared };
}

// Give equal weight to the selected period and the recommended artist's style.
// The directory already enforces language, availability and exclusions.
function previewIds(index: Index, mean: Float64Array, target: Float64Array, artist: Artist, source: Artist) {
  const scored: { id: number; score: number }[] = [];
  for (const id of artist.works.keys()) {
    if (source.works.has(id)) continue;
    const work = profile(index, mean, [id]);
    const score = work && artist.vector ? similarity(work, target) + similarity(work, artist.vector) : -2;
    scored.push({ id, score });
  }
  return scored.sort((a, b) => b.score - a.score || b.id - a.id).slice(0, 6);
}

function bySize(a: { count: number; name: string }, b: { count: number; name: string }) {
  return b.count - a.count || a.name.localeCompare(b.name);
}

export function artistMap(db: Database.Database, req: ArtistRequest): ArtistResult {
  const { artists, index, mean } = artistDirectory(db, filters({ language: req.language, excluded: req.exclude }));
  const saved = new Set(req.bookmarks);
  const taste = profile(index, mean, saved);
  const result: ArtistResult = { suggestions: [], hasTaste: !!taste };
  const skip = new Set<string>();
  let target: Float64Array | null = taste;
  if (!req.artist) {
    result.directory = Array.from(artists.values(), a => ({ name: a.name, count: a.works.size })).sort(bySize);
    if (!taste) return result;
    // A saved work can be outside the OCR snapshot or the current language.
    const rows = db.prepare('SELECT a.Artists FROM json_each(?) j CROSS JOIN catalog.HitomiColumnModel a WHERE a.Id=j.value')
      .pluck().iterate(JSON.stringify([...saved])) as Iterable<string | null>;
    for (const raw of rows) for (const name of bylines(raw)) skip.add(name);
  } else {
    const artist = artists.get(key(req.artist));
    if (!artist) return result;
    const ids = artistIds(artists, req);
    const counts = bookmarkTagCounts(db, [...ids])!;
    target = req.year === undefined ? artist.vector : profile(index, mean, ids);
    skip.add(artist.name);
    const years = new Map<number, number[]>();
    for (const [id, year] of artist.works) {
      if (!year) continue;
      if (!years.has(year)) years.set(year, []);
      years.get(year)!.push(id);
    }
    const history = req.year === undefined ? counts : bookmarkTagCounts(db, [...artist.works.keys()])!;
    const byTag = new Map(history.counts);
    result.profile = {
      ...counts, name: artist.name, affinity: taste && target ? similarity(taste, target) : null,
      years: Array.from(years, ([year, works]) => {
        // Compare the year with this artist's usual mix, with two pseudo-counts
        // to keep a single observation from dominating a larger body of work.
        const annual = bookmarkTagCounts(db, works)!.counts.filter(([id]) => index.atlas.points[id]);
        const tags = annual.map(([id, n]) => {
          const expected = (byTag.get(id) ?? 0) * works.length / history.matched;
          return { id, n, score: Math.sqrt(n) * Math.log((n + 2) / (expected + 2)) };
        }).sort((a, b) => b.score - a.score || b.n - a.n || index.idf[b.id] - index.idf[a.id] || a.id - b.id);
        return { year, count: works.length, tags: tags.slice(0, 3).map(t => t.id) };
      }).sort((a, b) => b.year - a.year),
    };
  }
  if (!target) return result;
  for (const { name, works, vector } of artists.values()) {
    if (!vector || works.size < 3 || skip.has(name)) continue;
    const score = similarity(target, vector);
    if (score > 0) result.suggestions.push({ name, count: works.size, similarity: score });
  }
  const rank = (s: ArtistResult['suggestions'][number]) => s.similarity * s.count / (s.count + 3);
  result.suggestions.sort((a, b) => rank(b) - rank(a) || bySize(a, b));
  result.suggestions.length = Math.min(12, result.suggestions.length);
  if (result.profile) {
    const counts = new Map(result.profile.counts);
    const source = artists.get(result.profile.name)!;
    const title = db.prepare('SELECT Id, Title FROM catalog.HitomiColumnModel WHERE Id=?');
    for (const entry of result.suggestions) {
      const artist = artists.get(entry.name)!;
      entry.previews = previewIds(index, mean, target, artist, source).map(({ id }) => title.get(id) as MapTitle);
      const other = bookmarkTagCounts(db, [...artist.works.keys()])!;
      entry.shared = other.counts.filter(([tag]) => counts.has(tag) && index.atlas.points[tag])
        .map(([tag, n]) => ({ tag, weight: n * counts.get(tag)! * index.idf[tag] ** 2 }))
        .sort((a, b) => b.weight - a.weight || a.tag - b.tag).slice(0, 5).map(t => t.tag);
    }
  }
  return result;
}
