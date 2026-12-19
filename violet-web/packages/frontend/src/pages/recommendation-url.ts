import { MAX_DIALOGUES } from '@violet-web/shared';
import type { RecommendationRequest } from '@violet-web/shared';
import type { RecommendationView } from '../stores/app-store';

export const MAX_SEEDS = 64;
const LEGACY_LIMIT = 12;
export const initial: RecommendationRequest = {
  ids: [], dialogue: undefined, excludeIds: [], adjustments: [], method: 'distinctive',
  nearby: false, minMatches: 1, offset: 0, limit: 30,
};

export interface Display {
  view: RecommendationView;
  width: number;
  zoom: boolean;
  panel?: boolean;
  seedsOpen?: boolean;
  selected: Record<number, string>;
  unfolded: number[];
}

export const validId = (id: number) => Number.isInteger(id) && id > 0 && id <= 0xffffffff;

function ids(raw: string | null, max: number) {
  return [...new Set((raw ?? '').split(',').filter(v => /^\d+$/.test(v)).map(Number).filter(validId))].slice(0, max);
}

function integer(raw: string | null, max: number) {
  const n = Number(raw);
  return Number.isInteger(n) && n >= 1 && n <= max ? n : 1;
}

export function dialogueValue(phrases: string[]) {
  return phrases.length > 1 ? phrases : phrases[0];
}

export function readRecommendationUrl(search: string, hash: string, defaults: Pick<Display, 'view' | 'width' | 'zoom'>) {
  const p = new URLSearchParams(search);
  const fragment = new URLSearchParams(hash.slice(1));
  const phrases: string[] = [];
  for (const raw of [...p.getAll('q'), ...fragment.getAll('q')]) {
    const phrase = raw.trim().replace(/\s+/g, ' ');
    const key = phrase.replace(/ /g, '');
    if (!/^[가-힣]{2,100}$/.test(key) || phrases.some(q => q.replace(/ /g, '') === key)) continue;
    phrases.push(phrase);
    if (phrases.length === MAX_DIALOGUES) break;
  }
  const dialogue = dialogueValue(phrases);
  const seeds = ids(p.get('ids'), MAX_SEEDS - Number(!!dialogue));
  const adjustments: RecommendationRequest['adjustments'] = [];
  for (const value of p.getAll('term')) {
    const match = /^([가-힣]{3,7}):(0|0\.5|1|2|3)(!)?$/.exec(value);
    if (!match || (match[3] && match[2] === '0') || adjustments.some(a => a.text === match[1])) continue;
    adjustments.push({ text: match[1], weight: Number(match[2]), required: !!match[3] });
    if (adjustments.length === 32) break;
  }
  // Old shared links use one-based pages of 12. New links use the same
  // zero-based p parameter and page size as the home and bookmark tabs.
  const legacy = !p.has('p') && validId(Number(p.get('page')));
  const limit = legacy ? LEGACY_LIMIT : initial.limit;
  const page = legacy ? Number(p.get('page')) - 1 : Number(p.get('p'));
  const input: RecommendationRequest = {
    ...initial, dialogue, ids: seeds, adjustments,
    method: p.get('method') === 'coverage' ? 'coverage' : 'distinctive',
    nearby: p.has('nearby') ? p.get('nearby') === '1' : !!dialogue,
    minMatches: integer(p.get('min'), 32),
    limit, offset: validId(page) ? page * limit : 0,
    excludeIds: ids(p.get('exclude') ?? fragment.get('exclude'), 5000)
      .filter(id => !seeds.includes(id)),
  };
  const view = p.get('view');
  const width = Number(p.get('width'));
  const selected: Record<number, string> = {};
  for (const value of p.getAll('scene').slice(0, initial.limit)) {
    const m = /^(\d+):([가-힣]{3,7})$/.exec(value);
    if (m && validId(Number(m[1]))) selected[Number(m[1])] = m[2];
  }
  const display: Display = {
    view: view === 'gallery' || view === 'pair' || view === 'strip' || view === 'compact' ? view : defaults.view,
    width: width >= 250 && width <= 650 && width % 10 === 0 ? width : defaults.width,
    zoom: p.has('zoom') ? p.get('zoom') !== '0' : defaults.zoom,
    panel: p.has('panel') ? p.get('panel') === '1' : undefined,
    seedsOpen: p.get('seeds') === '1',
    selected, unfolded: ids(p.get('unfold'), initial.limit),
  };
  return { input: dialogue || seeds.length ? input : initial, display };
}

export function recommendationUrl(input: RecommendationRequest, display: Display) {
  const p = new URLSearchParams();
  if (!input.dialogue && !input.ids.length) return { search: '', hash: '' };
  if (input.dialogue) for (const q of [input.dialogue].flat()) p.append('q', q);
  if (input.ids.length) p.set('ids', input.ids.join(','));
  if (input.limit === LEGACY_LIMIT) p.set('page', String(input.offset / LEGACY_LIMIT + 1));
  else if (input.offset) p.set('p', String(input.offset / input.limit));
  if (input.method !== initial.method) p.set('method', input.method);
  if (input.minMatches !== 1) p.set('min', String(input.minMatches));
  if (input.nearby !== !!input.dialogue) p.set('nearby', String(Number(input.nearby)));
  for (const a of input.adjustments) p.append('term', a.text + ':' + a.weight + (a.required ? '!' : ''));
  p.set('view', display.view);
  p.set('width', String(display.width));
  p.set('zoom', String(Number(display.zoom)));
  if (display.panel !== undefined) p.set('panel', String(Number(display.panel)));
  if (display.seedsOpen) p.set('seeds', '1');
  if (display.unfolded.length) p.set('unfold', display.unfolded.join(','));
  for (const [id, text] of Object.entries(display.selected)) p.append('scene', id + ':' + text);
  // Large exclusion lists belong in the fragment to avoid HTTP request line limits.
  const hash = new URLSearchParams();
  if (input.excludeIds.length) {
    const target = input.excludeIds.length > 100 ? hash : p;
    target.set('exclude', input.excludeIds.join(','));
  }
  if (p.toString().length > 6000) {
    const [first, ...rest] = p.getAll('q');
    if (first) p.set('q', first);
    for (const q of rest) hash.append('q', q);
  }
  return { search: p.toString(), hash: hash.toString() };
}
