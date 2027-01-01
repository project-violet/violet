import { statSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, resolve } from 'node:path';
import Database from 'better-sqlite3';
import type { Article, BookmarkTagCounts, MapNeighbor, MapTitle, MapWork, TagWorks } from '@violet-web/shared';
import { getDbPath } from './content-db.js';
import { attachSearch } from './tag-search.js';

const defaultPath = fileURLToPath(new URL('../../data/tag-map.sqlite', import.meta.url));
let current: { key: string; db: Database.Database; details: boolean; population: number } | undefined;

export function hasWorkDetails(db: Database.Database) {
  return current?.db === db && current.details;
}

// The original two-file installation must remain usable without recommendation data.
function attachWorks(db: Database.Database, works: string) {
  try {
    db.prepare('ATTACH DATABASE ? AS ocr').run(works);
    db.prepare('SELECT work,tag,hits FROM ocr.assignment');
    return db.prepare('SELECT count(*) FROM ocr.work').pluck().get() as number;
  } catch {
    return 0;
  }
}

function attachDetails(db: Database.Database, explore: string) {
  try {
    db.prepare('ATTACH DATABASE ? AS rec').run(explore);
    db.prepare('SELECT source,position,score,shared,candidate FROM rec.recommendations WHERE mode=?');
    const mismatch = db.prepare(
      'SELECT 1 FROM ocr.tag t LEFT JOIN rec.tag r ON r.id=t.id WHERE t.name IS NOT r.name LIMIT 1',
    ).get();
    return !mismatch;
  } catch {
    return false;
  }
}

export function closeTagMap() {
  current?.db.close();
  current = undefined;
}

export function openTagMap() {
  const path = resolve(process.env.TAG_MAP_DB_PATH || defaultPath);
  const content = resolve(getDbPath());
  const index = statSync(path, { throwIfNoEntry: false });
  const catalog = statSync(content, { throwIfNoEntry: false });
  if (!index?.isFile() || !catalog?.isFile()) {
    closeTagMap();
    return null;
  }
  const works = resolve(process.env.TAG_WORKS_DB_PATH || resolve(dirname(path), 'works.sqlite'));
  const explore = resolve(process.env.TAG_EXPLORE_DB_PATH || resolve(dirname(path), 'explore.sqlite'));
  const search = resolve(process.env.TAG_SEARCH_DB_PATH || resolve(dirname(path), 'tag-search.sqlite'));
  const details = [works, explore, search].map((file) => {
    const stat = statSync(file, { throwIfNoEntry: false });
    return stat?.isFile() ? [file, stat.ino, stat.mtimeMs] : null;
  });
  const key = JSON.stringify([path, index.ino, index.mtimeMs, content, catalog.ino, details]);
  if (current?.key === key) return current.db;
  closeTagMap();
  const db = new Database(path, { readonly: true, fileMustExist: true });
  try {
    if (db.pragma('user_version', { simple: true }) !== 1) throw new Error('Unsupported tag map');
    db.pragma('trusted_schema = OFF');
    db.pragma('query_only = ON');
    db.prepare('ATTACH DATABASE ? AS catalog').run(content);
    if (!db.prepare('SELECT 1 FROM main.atlas WHERE id=1').get()) throw new Error('Empty tag map');
    db.prepare('SELECT Id FROM catalog.HitomiColumnModel');
    const population = details[0] ? attachWorks(db, works) : 0;
    if (details[2]) attachSearch(db, search);
    current = { key, db, population, details: !!population && !!details[1] && attachDetails(db, explore) };
    return db;
  } catch (error) {
    db.close();
    throw error;
  }
}

export interface MapFilters {
  language: string;
  excluded: string[];
}

export function hasMapWorks(db: Database.Database) {
  return current?.db === db && current.population > 0;
}

// The UI reads bookmarks from the active Violet server. Only aggregate a supplied
// set of IDs here, so a separate read-only atlas never needs access to user.db.
export function bookmarkTagCounts(db: Database.Database, ids: number[]): BookmarkTagCounts | null {
  if (current?.db !== db || !current.population) return null;
  const unique = JSON.stringify([...new Set(ids)]);
  const matched = db.prepare(
    'SELECT count(*) FROM ocr.work WHERE id IN (SELECT value FROM json_each(?))',
  ).pluck().get(unique) as number;
  const counts = db.prepare(
    'SELECT a.tag,count(*) FROM json_each(?) b CROSS JOIN ocr.assignment a ' +
      'WHERE a.work=b.value GROUP BY a.tag',
  ).raw().all(unique) as BookmarkTagCounts['counts'];
  return { population: current.population, matched, counts };
}

const columns = new Map(
  Object.entries({
    artist: 'Artists',
    series: 'Series',
    character: 'Characters',
    group: 'Groups',
    male: 'Tags',
    female: 'Tags',
    tag: 'Tags',
    type: 'Type',
    lang: 'Language',
    uploader: 'Uploader',
    class: 'Class',
  }),
);

export function filters({ language, excluded }: MapFilters) {
  const conditions = ['a.ExistOnHitomi = 1'];
  const args: string[] = [];
  if (language !== 'all') {
    conditions.push('a.Language = ?');
    args.push(language);
  }
  for (const token of excluded) {
    const [kind, ...parts] = token.split(':');
    const column = columns.get(kind);
    if (!column || !parts.length) {
      if (token.trim()) {
        conditions.push("instr(lower(coalesce(a.Title, '')), lower(?)) = 0");
        args.push(token.replaceAll('_', ' '));
      }
      continue;
    }
    const term =
      kind === 'uploader'
        ? parts.join(':')
        : (kind === 'male' || kind === 'female' ? token : parts.join(':')).replaceAll('_', ' ');
    if (!term) continue;
    const needle = ['type', 'lang', 'uploader', 'class'].includes(kind) ? term : '|' + term + '|';
    conditions.push('instr(lower(coalesce(a.' + column + ", '')), lower(?)) = 0");
    args.push(needle);
  }
  return { sql: conditions.join(' AND '), args };
}

// Drive both joins from the small OCR snapshot, including on catalogs without FTS.
export function tagWorks(
  db: Database.Database,
  tag: number,
  before: number,
  filter: MapFilters,
): TagWorks | null {
  const links = db.prepare('SELECT links FROM related WHERE tag=?').pluck().get(tag);
  if (typeof links !== 'string') return null;
  const { sql, args } = filters(filter);
  const articles = db
    .prepare(
      'SELECT a.* FROM posting AS p CROSS JOIN catalog.HitomiColumnModel AS a ' +
        'WHERE p.tag=? AND p.work<? AND a.Id=p.work AND ' +
        sql +
        ' ORDER BY p.work DESC LIMIT 25',
    )
    .all(tag, before, ...args) as Article[];
  return {
    links: JSON.parse(links),
    articles: articles.slice(0, 24),
    next: articles.length > 24 ? articles[23].Id : null,
  };
}

export function findTitles(db: Database.Database, q: string, filter: MapFilters): MapTitle[] {
  const { sql, args } = filters(filter);
  const id = /^#?\d{1,12}$/.test(q) ? Number(q.replace('#', '')) : null;
  return db
    .prepare(
      'SELECT a.Id,a.Title FROM title t CROSS JOIN catalog.HitomiColumnModel a ' +
        'WHERE ' +
        (id === null ? 'instr(lower(t.name), lower(?))>0' : 't.id=?') +
        ' AND a.Id=t.id AND ' +
        sql +
        ' ORDER BY t.id DESC LIMIT 4',
    )
    .all(id ?? q, ...args) as MapTitle[];
}

export function mapWork(db: Database.Database, id: number, filter: MapFilters): MapWork | null {
  const { sql, args } = filters(filter);
  const source = db.prepare(
    'SELECT a.Id,a.Title FROM catalog.HitomiColumnModel a JOIN main.title t ON t.id=a.Id ' +
      'WHERE a.Id=? AND ' + sql,
  ).get(id, ...args) as MapTitle | undefined;
  if (!source) return null;

  // Probe by (work,tag) in the evidence DB, then by (tag,work) in the map.
  const tags = db.prepare(
    'SELECT s.tag AS id,s.hits,r.works AS frequency FROM ocr.assignment s ' +
      'CROSS JOIN rec.tag r CROSS JOIN main.posting p ' +
      'WHERE s.work=? AND r.id=s.tag AND p.tag=s.tag AND p.work=s.work ' +
      'ORDER BY s.hits DESC,r.works,s.tag',
  ).all(id) as { id: number; hits: number; frequency: number }[];
  if (!tags.length || tags.length !== db.prepare('SELECT tags FROM rec.work WHERE id=?').pluck().get(id)) {
    throw new Error('Inconsistent tag snapshots');
  }

  // Keep the original ranks even when language or exclusion filters hide a candidate.
  const rows = db.prepare(
    'SELECT a.Id,a.Title,n.position AS rank,n.score,n.shared AS expected FROM rec.recommendations n ' +
      'CROSS JOIN catalog.HitomiColumnModel a WHERE n.source=? AND n.mode=\'mix65\' ' +
      'AND n.position BETWEEN 1 AND 10 AND a.Id=n.candidate AND a.Id<>n.source AND ' +
      sql + ' ORDER BY n.position',
  ).all(id, ...args) as (Omit<MapNeighbor, 'shared'> & { expected: number })[];
  // Rare shared tags contribute more to the TF-IDF component.
  const distinctive = [...tags].sort((a, b) => a.frequency - b.frequency);
  const assigned = db.prepare('SELECT tag FROM ocr.assignment WHERE work=?').pluck();
  const neighbors = rows.map(({ expected, ...candidate }) => {
    const other = new Set(assigned.all(candidate.Id));
    const shared = distinctive.filter((tag) => other.has(tag.id)).map((tag) => tag.id);
    if (shared.length !== expected) throw new Error('Inconsistent shared tag count');
    return { ...candidate, shared };
  });
  return { ...source, tags: tags.map(({ id, hits }) => ({ id, hits })), neighbors };
}
