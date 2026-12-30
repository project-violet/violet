import { statSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { resolve } from 'node:path';
import Database from 'better-sqlite3';
import type { Article, MapTitle, TagWorks } from '@violet-web/shared';
import { getDbPath } from './content-db.js';

const defaultPath = fileURLToPath(new URL('../../data/tag-map.sqlite', import.meta.url));
let current: { key: string; db: Database.Database } | undefined;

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
  const key = JSON.stringify([path, index.ino, index.mtimeMs, content, catalog.ino]);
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
    current = { key, db };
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

function filters({ language, excluded }: MapFilters) {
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
