import { Router } from 'express';
import { openTagMap, findTitles, tagWorks } from '../services/tag-map.js';

export const tagMapRouter = Router();

tagMapRouter.get('/status', (_req, res) => {
  try {
    res.json({ available: !!openTagMap() });
  } catch {
    res.json({ available: false });
  }
});

tagMapRouter.get('/map', (_req, res) => {
  const db = openTagMap();
  if (!db) return res.sendStatus(503);
  const json = db.prepare('SELECT payload FROM atlas WHERE id=1').pluck().get();
  if (typeof json !== 'string') return res.sendStatus(503);
  res.type('json').send(json);
});

tagMapRouter.get(['/works', '/titles'], (req, res) => {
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
