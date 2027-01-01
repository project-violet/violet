import { Router } from 'express';
import { openTagMap, findTitles, tagWorks, hasWorkDetails, mapWork, hasMapWorks, bookmarkTagCounts, filters } from '../services/tag-map.js';
import { hasSearch, searchMap } from '../services/tag-search.js';
import { artistSearch, artistMap, bylines } from '../services/tag-artists.js';
import type { ArtistRequest, MapSearchRequest } from '@violet-web/shared';

export const tagMapRouter = Router();

tagMapRouter.get('/status', (_req, res) => {
  try {
    const db = openTagMap();
    res.json({
      available: !!db,
      workDetails: db && hasWorkDetails(db) ? true : undefined,
      taste: db && hasMapWorks(db) ? true : undefined,
      search: db && hasSearch(db) ? true : undefined,
      artists: db && hasSearch(db) && hasMapWorks(db) ? true : undefined,
    });
  } catch {
    res.json({ available: false });
  }
});

// Keep bookmark IDs out of URLs and access logs. This query never writes data.
tagMapRouter.post('/taste', (req, res) => {
  res.set('Cache-Control', 'private, no-store');
  const ids: unknown = req.body?.ids;
  if (!Array.isArray(ids) || ids.length > 4096 ||
      !ids.every((id) => Number.isSafeInteger(id) && id > 0 && id <= 0xffffffff)) {
    return res.sendStatus(400);
  }
  const db = openTagMap();
  const result = db && bookmarkTagCounts(db, ids);
  return result ? res.json(result) : res.sendStatus(503);
});

function validIds(value: unknown, min = 0): value is number[] {
  return Array.isArray(value) && value.every(id => Number.isSafeInteger(id) && id >= min && id <= 0xffffffff);
}

function validArtistRequest(body: ArtistRequest) {
  return body && validIds(body.bookmarks, 1) &&
    (body.artist === undefined || (typeof body.artist === 'string' && body.artist.trim() && body.artist.length <= 256)) &&
    (body.year === undefined || (body.artist && Number.isInteger(body.year) && body.year >= 1900 && body.year <= 2100)) &&
    ['all', 'korean', 'english', 'chinese', 'japanese'].includes(body.language) &&
    Array.isArray(body.exclude) && body.exclude.length <= 256 &&
    body.exclude.every(s => typeof s === 'string' && s.length <= 256);
}

tagMapRouter.post('/artists', (req, res) => {
  res.set('Cache-Control', 'private, no-store');
  if (!validArtistRequest(req.body)) return res.sendStatus(400);
  const db = openTagMap();
  if (!db || !hasSearch(db) || !hasMapWorks(db)) return res.sendStatus(503);
  return res.json(artistMap(db, req.body));
});

tagMapRouter.post('/search', (req, res) => {
  res.set('Cache-Control', 'private, no-store');
  const body = req.body as MapSearchRequest;
  if (!validArtistRequest(body) || !validIds(body.tags) || !validIds(body.groups) ||
      (body.similarToArtist !== undefined && (typeof body.similarToArtist !== 'boolean' || !body.artist)) ||
      (!body.artist && !body.tags.length && !body.groups.length) || !['any', 'all'].includes(body.match) ||
      !['similar', 'personal', 'latest'].includes(body.sort) || typeof body.hideSaved !== 'boolean' ||
      !Number.isSafeInteger(body.offset) || body.offset < 0) return res.sendStatus(400);
  const db = openTagMap();
  if (!db || !hasSearch(db) || (body.artist && !hasMapWorks(db))) return res.sendStatus(503);
  const filter = filters({ language: body.language, excluded: body.exclude });
  const scope = body.artist ? artistSearch(db, filter, body) : undefined;
  const page = searchMap(db, {
    ...body, tags: [...new Set(body.tags)], groups: [...new Set(body.groups)],
  }, filter, scope);
  return page ? res.json(page) : res.sendStatus(400);
});

tagMapRouter.get('/map', (_req, res) => {
  const db = openTagMap();
  if (!db) return res.sendStatus(503);
  const json = db.prepare('SELECT payload FROM atlas WHERE id=1').pluck().get();
  if (typeof json !== 'string') return res.sendStatus(503);
  res.type('json').send(json);
});

tagMapRouter.get(['/works', '/titles', '/work'], (req, res) => {
  const { tag, q, before, language = 'all', exclude } = req.query;
  const excluded = exclude === undefined ? [] : Array.isArray(exclude) ? exclude : [exclude];
  if (
    typeof language !== 'string' ||
    !['all', 'korean', 'english', 'chinese', 'japanese'].includes(language) ||
    excluded.length > 256 ||
    !excluded.every((s) => typeof s === 'string' && s.length <= 256)
  ) {
    return res.sendStatus(400);
  }
  const db = openTagMap();
  if (!db) return res.sendStatus(503);
  const filter = { language, excluded: excluded as string[] };
  if (req.path === '/work') {
    const { id } = req.query;
    if (typeof id !== 'string' || !/^[1-9]\d{0,11}$/.test(id)) return res.sendStatus(400);
    if (!hasWorkDetails(db)) return res.sendStatus(503);
    const work = mapWork(db, Number(id), filter);
    if (work && hasSearch(db)) {
      const raw = db.prepare('SELECT Artists FROM catalog.HitomiColumnModel WHERE Id=?').pluck().get(work.Id);
      work.artists = [...bylines(raw as string | null)];
    }
    return work ? res.json(work) : res.sendStatus(404);
  }
  if (req.path === '/titles') {
    if (typeof q !== 'string' || !q.trim() || q.length > 100) return res.sendStatus(400);
    return res.json(findTitles(db, q.trim(), filter));
  }
  if (
    typeof tag !== 'string' ||
    !/^\d{1,8}$/.test(tag) ||
    (before !== undefined && (typeof before !== 'string' || !/^\d{1,12}$/.test(before)))
  ) {
    return res.sendStatus(400);
  }
  const result = tagWorks(
    db,
    Number(tag),
    before === undefined ? Number.MAX_SAFE_INTEGER : Number(before),
    filter,
  );
  if (!result) return res.sendStatus(404);
  res.json(result);
});
