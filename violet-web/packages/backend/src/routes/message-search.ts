import { MAX_DIALOGUES } from '@violet-web/shared';
import { Router } from 'express';
import type {
  MessageSearchHistoryResponse,
  MessageSearchMode,
  MessageSearchResponse,
  MessageSearchResult,
  MessageSearchStatusResponse,
  RecommendationRequest,
  RecommendationResponse,
} from '@violet-web/shared';
import { getUserDb } from '../services/user-db.js';
import { getContentDb, isContentDbReady } from '../services/content-db.js';
import { parseDateBounds } from '../services/publication-date.js';
import { parseArticleIdBound, resolveMessageSearchRange, type ArticleIdRange } from '../services/message-search-range.js';
import { resolveMessageSearchIds } from '../services/message-search-scope.js';

export const messageSearchRouter = Router();

const MODES = new Set<MessageSearchMode>(['contains', 'similar', 'lcs']);
const DEFAULT_FSCM_BASE_URL = 'http://127.0.0.1:12332';
const DEFAULT_TIMEOUT_MS = 120_000;
const STATUS_TIMEOUT_MS = 5_000;

interface FscmRawResult {
  Id?: unknown;
  Page?: unknown;
  Correctness?: unknown;
  MatchScore?: unknown;
  Rect?: unknown;
}

function isLoopbackUrl(value: string): boolean {
  try {
    const url = new URL(value);
    return url.hostname === 'localhost' || url.hostname === '127.0.0.1' || url.hostname === '::1';
  } catch {
    return false;
  }
}

function normalizeBaseUrl(raw: unknown): string | null {
  const configured = process.env.FSCM_BASE_URL?.trim();
  const requested = typeof raw === 'string' && raw.trim() ? raw.trim() : '';
  const value = configured && (!requested || isLoopbackUrl(requested))
    ? configured
    : requested || DEFAULT_FSCM_BASE_URL;

  try {
    const url = new URL(value);
    if (url.protocol !== 'http:' && url.protocol !== 'https:') return null;
    return url.origin;
  } catch {
    return null;
  }
}

function getTimeoutMs(statusCheck = false): number {
  if (statusCheck) return STATUS_TIMEOUT_MS;
  const parsed = Number(process.env.FSCM_TIMEOUT_MS);
  return Number.isFinite(parsed) && parsed > 0 ? parsed : DEFAULT_TIMEOUT_MS;
}

export function buildFscmSearchUrl(
  baseUrl: string,
  mode: MessageSearchMode,
  query: string,
  articleId: string | null = null,
  limit?: number,
  range: ArticleIdRange = {},
): string {
  const route = articleId
    ? `${mode === 'similar' ? 'wsimilar' : 'wcontains'}/${encodeURIComponent(articleId)}`
    : mode;
  const url = new URL(`${baseUrl}/${route}/${encodeURIComponent(query)}`);
  if (limit !== undefined) {
    url.searchParams.set('limit', String(limit));
  }
  if (range.idMin !== undefined) url.searchParams.set('id_min', String(range.idMin));
  if (range.idMax !== undefined) url.searchParams.set('id_max', String(range.idMax));
  return url.toString();
}

interface FetchFscmOptions {
  statusCheck?: boolean;
  limit?: number;
  range?: ArticleIdRange;
  ids?: number[];
}

async function fetchFscm(
  baseUrl: string,
  mode: MessageSearchMode,
  query: string,
  articleId: string | null = null,
  options: FetchFscmOptions = {},
): Promise<unknown> {
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), getTimeoutMs(options.statusCheck ?? false));
  const upstreamUrl = options.ids !== undefined
    ? `${baseUrl}/${mode === 'similar' ? 'wsimilar' : 'wcontains'}/`
    : buildFscmSearchUrl(baseUrl, mode, query, articleId, options.limit, options.range);

  try {
    const response = await fetch(upstreamUrl, {
      signal: controller.signal,
      ...(options.ids !== undefined ? {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ ids: options.ids, query, limit: options.limit }),
      } : {}),
    });
    if (!response.ok) {
      throw new Error(`fscm returned ${response.status}`);
    }
    return await response.json();
  } finally {
    clearTimeout(timeout);
  }
}

function normalizeArticleId(raw: unknown): string | null {
  const value = typeof raw === 'string' ? raw.trim() : '';
  if (!value) return null;
  return /^\d+$/.test(value) ? value : '';
}

function toFiniteNumber(value: unknown): number | null {
  const num = typeof value === 'number' ? value : Number(value);
  return Number.isFinite(num) ? num : null;
}

function normalizeResult(raw: FscmRawResult): MessageSearchResult | null {
  const articleId = toFiniteNumber(raw.Id);
  const page = toFiniteNumber(raw.Page);
  const correctness = toFiniteNumber(raw.Correctness);

  if (articleId === null || page === null || correctness === null) return null;
  if (!Array.isArray(raw.Rect) || raw.Rect.length !== 4) return null;

  const rect = raw.Rect.map(toFiniteNumber);
  if (rect.some((value) => value === null)) return null;

  const matchScore =
    typeof raw.MatchScore === 'number' || typeof raw.MatchScore === 'string'
      ? raw.MatchScore
      : '';

  return {
    articleId,
    page,
    rect: rect as [number, number, number, number],
    matchScore,
    correctness,
  };
}

function escapeLike(value: string): string {
  return value.replace(/[\\%_]/g, (match) => `\\${match}`);
}

function isDialogue(value: unknown): value is string {
  return typeof value === 'string' && /^[가-힣]{2,100}$/.test(value.replace(/\s/g, ''));
}

function registerHistory(path: string, table: 'MessageSearchHistory' | 'RecommendationSearchHistory') {
  messageSearchRouter.get(path, (req, res) => {
    const q = ((req.query.q as string) || '').trim();
    const parsedLimit = parseInt(req.query.limit as string);
    const limit = Number.isFinite(parsedLimit)
      ? Math.max(1, Math.min(5_000, parsedLimit))
      : null;
    const db = getUserDb();

    const baseSql = `SELECT Query as query, SearchCount as searchCount, LastSearchedAt as lastSearchedAt
      FROM ${table}`;
    const whereSql = q ? ` WHERE Query COLLATE NOCASE LIKE ? ESCAPE '\\'` : '';
    const limitSql = limit === null ? '' : ' LIMIT ?';
    const params = q ? [`%${escapeLike(q)}%`] : [];
    if (limit !== null) params.push(String(limit));

    const rows = db
      .prepare(`${baseSql}${whereSql} ORDER BY LastSearchedAt DESC${limitSql}`)
      .all(...params);

    const response: MessageSearchHistoryResponse = {
      items: rows as MessageSearchHistoryResponse['items'],
    };
    res.json(response);
  });

  messageSearchRouter.post(path, (req, res) => {
    const query = typeof req.body?.query === 'string' ? req.body.query.trim() : '';

    if (table === 'RecommendationSearchHistory' && !isDialogue(query)) {
      res.status(400).json({ error: 'Invalid dialogue.' });
      return;
    }
    if (!query) {
      res.status(400).json({ error: 'Request body "query" is required.' });
      return;
    }

    const db = getUserDb();
    const now = new Date().toISOString();
    db.prepare(
      `INSERT INTO ${table} (Query, SearchCount, LastSearchedAt)
       VALUES (?, 1, ?)
       ON CONFLICT(Query) DO UPDATE SET
         SearchCount = SearchCount + 1,
         LastSearchedAt = excluded.LastSearchedAt`,
    ).run(query, now);

    res.json({ ok: true });
  });
}

registerHistory('/history', 'MessageSearchHistory');
registerHistory('/recommend/history', 'RecommendationSearchHistory');

messageSearchRouter.get('/', async (req, res) => {
  const q = ((req.query.q as string) || '').trim();
  const mode = ((req.query.mode as string) || 'contains') as MessageSearchMode;
  const limit = Math.max(1, Math.min(500, parseInt(req.query.limit as string) || 100));
  const baseUrl = normalizeBaseUrl(req.query.baseUrl);
  const articleId = normalizeArticleId(req.query.articleId);

  if (!q) {
    res.status(400).json({ error: 'Query parameter "q" is required.' });
    return;
  }

  if (!MODES.has(mode)) {
    res.status(400).json({ error: 'Invalid message search mode.' });
    return;
  }

  if (articleId === '') {
    res.status(400).json({ error: 'Invalid articleId.' });
    return;
  }

  if (articleId && mode === 'lcs') {
    res.status(400).json({ error: 'Work-scoped search supports contains or similar mode.' });
    return;
  }

  if (!baseUrl) {
    res.status(400).json({ error: 'Invalid fscm baseUrl.' });
    return;
  }

  if (req.query.articleQuery !== undefined && (typeof req.query.articleQuery !== 'string' || req.query.articleQuery.length > 2000)) {
    res.status(400).json({ error: 'Invalid article query.', code: 'INVALID_ARTICLE_QUERY' });
    return;
  }
  const articleQuery = ((req.query.articleQuery as string) || '').trim();
  if (articleQuery && mode === 'lcs') {
    res.status(400).json({ error: 'Work conditions support contains or similar mode.', code: 'UNSUPPORTED_FILTER_MODE' });
    return;
  }
  let ids: number[] | undefined;
  let range: ArticleIdRange | null;
  try {
    for (const date of [req.query.from, req.query.to]) {
      if (date !== undefined && typeof date !== 'string') throw new Error('Invalid date');
    }
    const from = req.query.from as string | undefined;
    const to = req.query.to as string | undefined;
    parseDateBounds(from, to);
    const bounds = { idMin: parseArticleIdBound(req.query.idMin), idMax: parseArticleIdBound(req.query.idMax) };
    if ((bounds.idMin ?? 0) > (bounds.idMax ?? 0xffffffff)) throw new Error('Reversed article ID range');
    if ((from || to || articleQuery) && !isContentDbReady()) {
      res.status(503).json({ error: 'Database syncing, please wait.' });
      return;
    }
    if (articleQuery) {
      ids = resolveMessageSearchIds(getContentDb(), articleQuery, { from, to, ...bounds }, articleId ? Number(articleId) : undefined);
      range = bounds;
    } else {
      range = resolveMessageSearchRange(from || to ? getContentDb() : undefined, from, to, bounds);
    }
  } catch (error) {
    res.status(400).json({
      error: error instanceof Error ? error.message : 'Invalid search range.',
      ...(articleQuery ? { code: 'INVALID_ARTICLE_QUERY' } : {}),
    });
    return;
  }
  if (ids?.length === 0) {
    res.json({ query: q, mode, total: 0, results: [], articleQuery });
    return;
  }
  if (!range || (articleId && (Number(articleId) < (range.idMin ?? 0) || Number(articleId) > (range.idMax ?? 0xffffffff)))) {
    res.json({ query: q, mode, total: 0, results: [] } satisfies MessageSearchResponse);
    return;
  }

  try {
    const raw = await fetchFscm(baseUrl, mode, q, articleId, { limit, range, ids });

    if (!Array.isArray(raw)) {
      res.status(502).json({ error: 'fscm returned an invalid response.' });
      return;
    }

    const results = raw
      .map((item) => normalizeResult(item as FscmRawResult))
      .filter((item): item is MessageSearchResult => item !== null);

    if (ids) {
      const allowed = new Set(ids);
      if (results.some((item) => !allowed.has(item.articleId))) throw new Error('FSCM ignored article scope');
    }
    const response: MessageSearchResponse = {
      ...(articleQuery ? { articleQuery } : {}),
      query: q,
      mode,
      total: results.length,
      results: results.slice(0, limit),
    };

    res.json(response);
  } catch (error) {
    console.error('Message search proxy error:', error);
    res.status(502).json({ error: 'Failed to reach fscm search server.' });
  }
});

messageSearchRouter.post('/scoped', async (req, res) => {
  const q = typeof req.body?.q === 'string' ? req.body.q.trim() : '';
  const mode = req.body?.mode ?? 'contains';
  const ids: unknown = req.body?.ids;
  const baseUrl = normalizeBaseUrl(req.body?.baseUrl);
  const rawLimit = req.body?.limit ?? 100;
  if (!q || !['contains', 'similar'].includes(mode) || !baseUrl
    || !Number.isInteger(rawLimit) || rawLimit < 1 || rawLimit > 500
    || !Array.isArray(ids)
    || ids.some((id) => !Number.isInteger(id) || id < 0 || id > 0xffffffff)) {
    res.status(400).json({ error: 'Expected a query, contains/similar mode, limit 1–500 and unsigned article IDs.' });
    return;
  }
  const scope = [...new Set(ids as number[])].sort((a, b) => a - b);
  if (!scope.length) {
    res.json({ query: q, mode, total: 0, results: [] } satisfies MessageSearchResponse);
    return;
  }
  try {
    const raw = await fetchFscm(baseUrl, mode, q, null, { ids: scope, limit: rawLimit });
    if (!Array.isArray(raw)) throw new Error('Invalid scoped response');
    const results = raw.map((item) => normalizeResult(item as FscmRawResult))
      .filter((item): item is MessageSearchResult => item !== null);
    // An incompatible server must fail rather than silently return global results.
    const allowed = new Set(scope);
    if (results.some((item) => !allowed.has(item.articleId))) throw new Error('FSCM ignored article scope');
    res.json({ query: q, mode, total: results.length, results: results.slice(0, rawLimit) } satisfies MessageSearchResponse);
  } catch (error) {
    console.error('Scoped message search error:', error);
    res.status(502).json({ error: 'Failed to perform scoped message search.' });
  }
});

// Mobile status is independent of search admission and does not scan the corpus.
// Older servers return 404; non-mobile servers return null. Keep their legacy probe.
async function isMobileServerReady(baseUrl: string): Promise<boolean> {
  const response = await fetch(`${baseUrl}/mobile/status`, {
    signal: AbortSignal.timeout(STATUS_TIMEOUT_MS),
  });
  if (response.status === 404) return false;
  if (!response.ok) throw new Error(`fscm returned ${response.status}`);
  const status: unknown = await response.json();
  if (status === null) return false;
  if (typeof status === 'object' && 'enabled' in status && status.enabled === true) return true;
  throw new Error('fscm returned an invalid status response.');
}

messageSearchRouter.get('/status', async (req, res) => {
  const baseUrl = normalizeBaseUrl(req.query.baseUrl);

  if (!baseUrl) {
    res.status(400).json({ ok: false, baseUrl: '', error: 'Invalid fscm baseUrl.' });
    return;
  }

  try {
    if (await isMobileServerReady(baseUrl)) {
      const response: MessageSearchStatusResponse = { ok: true, baseUrl };
      res.json(response);
      return;
    }
    const raw = await fetchFscm(baseUrl, 'contains', 'test', null, { statusCheck: true });
    if (!Array.isArray(raw)) {
      const response: MessageSearchStatusResponse = {
        ok: false,
        baseUrl,
        error: 'fscm returned an invalid response.',
      };
      res.status(502).json(response);
      return;
    }

    const response: MessageSearchStatusResponse = {
      ok: true,
      baseUrl,
      sampleCount: raw.length,
    };
    res.json(response);
  } catch (error) {
    const message = error instanceof Error ? error.message : 'Unknown error';
    const response: MessageSearchStatusResponse = {
      ok: false,
      baseUrl,
      error: message,
    };
    res.status(502).json(response);
  }
});

const validId = (id: unknown) => typeof id === 'number' && Number.isInteger(id) && id > 0 && id <= 0xffffffff;
const validPhrase = (text: unknown) => typeof text === 'string' && /^[가-힣]{3,7}$/.test(text);

function validRecommendations(data: RecommendationResponse, input: RecommendationRequest): boolean {
  const hidden = new Set([...input.ids, ...input.excludeIds]);
  if (input.dialogue !== undefined) {
    if (!Array.isArray(data?.scenes) || data.scenes.length + input.ids.length > 64
      || !Number.isInteger(data.dialogueCount) || data.dialogueCount < data.scenes.length) return false;
    for (const scene of data.scenes) {
      if (!validId(scene?.articleId) || !Number.isInteger(scene.page) || scene.page < 0) return false;
      if (scene.otherPages !== undefined && (!Array.isArray(scene.otherPages)
        || scene.otherPages.length >= MAX_DIALOGUES || scene.otherPages.some(p => !Number.isInteger(p) || p < 0))) return false;
      hidden.add(scene.articleId);
    }
  }
  return Number.isInteger(data?.corpusSize) && Number.isInteger(data.seedGroups)
    && Number.isFinite(data.elapsedMs) && typeof data.reused === 'boolean'
    && Array.isArray(data.missingIds) && data.missingIds.every(id => input.ids.includes(id))
    && Array.isArray(data.terms) && data.terms.length <= 32
    && data.terms.every(t => validPhrase(t?.text) && Number.isInteger(t.seedCount)
      && Number.isInteger(t.groupCount) && Number.isInteger(t.workCount) && Number.isFinite(t.importance))
    && Array.isArray(data.results) && data.results.length <= input.limit
    && Number.isInteger(data.total) && data.total >= data.results.length
    && data.results.every(work => validId(work?.articleId) && !hidden.has(work.articleId)
      && Number.isFinite(work.score) && Array.isArray(work.matches)
      && work.matches.length >= input.minMatches && work.matches.length <= data.terms.length
      && work.matches.every(m => Number.isInteger(m?.term) && m.term >= 0 && m.term < data.terms.length
        && typeof m.text === 'string' && Number.isInteger(m.page) && m.page >= 0
        && Number.isFinite(m.correctness) && Array.isArray(m.rect) && m.rect.length === 4 && m.rect.every(Number.isFinite)));
}

// Reuse dialogue search's server selection. Only forward recommendation fields.
messageSearchRouter.post('/recommend', async (req, res) => {
  const { baseUrl: requested, ids, excludeIds, method, nearby, minMatches, offset, limit, adjustments } = req.body ?? {};
  const baseUrl = normalizeBaseUrl(requested);
  const input: RecommendationRequest = { ids, excludeIds, method, nearby, minMatches, offset, limit, adjustments };
  const dialogue = req.body?.dialogue;
  if (dialogue !== undefined) {
    const phrases = Array.isArray(dialogue) ? dialogue : [dialogue];
    if (!phrases.length || phrases.length > MAX_DIALOGUES || !phrases.every(isDialogue)) {
      res.status(400).json({ code: 'INVALID_RECOMMENDATION' });
      return;
    }
    input.dialogue = dialogue;
  }
  if (!baseUrl || !Array.isArray(input.ids) || (!input.ids.length && !input.dialogue)
    || input.ids.length > (input.dialogue ? 63 : 64)
    || !input.ids.every(validId) || !Array.isArray(input.excludeIds) || input.excludeIds.length > 5000
    || !input.excludeIds.every(validId) || !['distinctive', 'coverage'].includes(input.method)
    || typeof input.nearby !== 'boolean' || !Number.isSafeInteger(input.offset) || input.offset < 0
    || !Number.isInteger(input.limit) || input.limit < 1 || input.limit > 60
    || !Number.isInteger(input.minMatches) || input.minMatches < 1 || input.minMatches > 32
    || !Array.isArray(input.adjustments) || input.adjustments.length > 32
    || input.adjustments.some(a => !a || !validPhrase(a.text) || typeof a.weight !== 'number'
      || !(a.weight >= 0 && a.weight <= 3) || typeof a.required !== 'boolean' || (a.required && !a.weight))
    || new Set(input.adjustments.map(a => a.text)).size !== input.adjustments.length) {
    res.status(400).json({ code: 'INVALID_RECOMMENDATION' });
    return;
  }
  input.adjustments = input.adjustments.map(({ text, weight, required }) => ({ text, weight, required }));
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), getTimeoutMs());
  res.once('close', () => controller.abort());
  try {
    const response = await fetch(new URL('/recommend', baseUrl), {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(input),
      redirect: 'error',
      signal: controller.signal,
    });
    if ([404, 405, 501].includes(response.status)) {
      res.status(501).json({ code: 'RECOMMENDATIONS_UNAVAILABLE' });
      return;
    }
    if (!response.ok) {
      res.status([400, 413, 422].includes(response.status) ? response.status : 502)
        .json({ code: 'RECOMMENDATIONS_FAILED' });
      return;
    }
    const data = await response.json();
    if (!validRecommendations(data, input)) throw new Error('Invalid FSCM recommendation response');
    res.json(data);
  } catch {
    if (!res.destroyed) res.status(502).json({ code: 'RECOMMENDATIONS_FAILED' });
  } finally {
    clearTimeout(timeout);
  }
});
