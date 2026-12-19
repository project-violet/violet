import { useEffect, useRef, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { isAxiosError } from 'axios';
import { Bookmark, ChevronLeft, ChevronRight, Pin, Plus, RotateCcw, Telescope, X } from 'lucide-react';
import { create } from 'zustand';
import type { RecommendationRequest, RecommendationTerm, TermAdjustment } from '@violet-web/shared';
import { getBookmarkArticles } from '../api/bookmarks';
import { recommendWorks } from '../api/message-search';
import { useBookmarkGroups } from '../hooks/useBookmarks';
import { useAppStore } from '../stores/app-store';
import { WorkThumbnail } from '../components/common/WorkThumbnail';
import { RecommendationResult } from '../components/recommendations/RecommendationResult';
import s from './RecommendationPage.module.css';

const MAX_SEEDS = 64;
const initial: RecommendationRequest = {
  ids: [], excludeIds: [], adjustments: [], method: 'distinctive',
  nearby: false, minMatches: 1, offset: 0, limit: 12,
};

// Keep the experiment when returning from the reader, without persisting bookmark data.
const useExperiment = create<{ input: RecommendationRequest; update: (patch: Partial<RecommendationRequest>) => void }>(set => ({
  input: initial,
  update: patch => set(({ input }) => ({ input: { ...input, offset: 0, ...patch } })),
}));

function changeSeeds(ids: number[]) {
  const { input, update } = useExperiment.getState();
  const next = Array.from(new Set(ids)).slice(0, MAX_SEEDS);
  if (!next.length) return update(initial);
  if (next.length === input.ids.length && next.every((id, i) => input.ids[i] === id)) return;
  update({ ids: next, adjustments: [], excludeIds: input.excludeIds.filter(id => !next.includes(id)) });
}

const validId = (id: number) => Number.isInteger(id) && id > 0 && id <= 0xffffffff;

function SeedPicker({ missing }: { missing: number[] }) {
  const { t } = useTranslation();
  const { input: { ids } } = useExperiment();
  const { data: groups, isError } = useBookmarkGroups();
  const [text, setText] = useState('');
  const [group, setGroup] = useState('');
  const [note, setNote] = useState('');
  const [loading, setLoading] = useState(false);

  async function importGroup() {
    setLoading(true);
    try {
      const rows = await getBookmarkArticles(Number(group));
      const added = rows.map(r => Number(r.Article)).filter(validId);
      const all = Array.from(new Set([...useExperiment.getState().input.ids, ...added]));
      setNote(!added.length ? 'emptyGroup' : all.length > MAX_SEEDS ? 'truncated' : '');
      changeSeeds(all);
    } catch {
      setNote('bookmarkError');
    } finally {
      setLoading(false);
    }
  }

  return (
    <section className={s.seeds}>
      <div className={s.row}>
        <h2>{t('recommend.seeds')} <small>{ids.length} / {MAX_SEEDS}</small></h2>
        {ids.length > 0 && <button className={s.link} disabled={loading} onClick={() => {
          changeSeeds([]); setNote(''); setText(''); setGroup('');
        }}><RotateCcw size={14} />{t('recommend.clear')}</button>}
      </div>
      <div className={s.sources}>
        <form onSubmit={e => {
          e.preventDefault();
          const values = text.trim().split(/[\s,]+/).map(v => /^#?\d+$/.test(v) ? Number(v.replace('#', '')) : NaN);
          if (!values.every(validId)) return setNote('invalid');
          const next = [...new Set([...ids, ...values])];
          if (next.length > MAX_SEEDS) return setNote('limit');
          changeSeeds(next); setText(''); setNote('');
        }}>
          <input aria-label={t('recommend.ids')} placeholder={t('recommend.ids')} value={text}
            onChange={e => setText(e.target.value)} />
          <button className={s.primary} disabled={!text.trim() || loading}><Plus size={16} />{t('recommend.add')}</button>
        </form>
        <div className={s.group}>
          <select aria-label={t('recommend.group')} value={group} onChange={e => setGroup(e.target.value)}>
            <option value="">{t('recommend.group')}</option>
            {groups?.map(g => <option value={g.Id} key={g.Id}>
              {g.Name === 'violet_default' ? t('bookmarks.uncategorized') : g.Name}
            </option>)}
          </select>
          <button className={s.secondary} disabled={!group || loading} onClick={importGroup}>
            <Bookmark size={15} />{t('recommend.import')}
          </button>
        </div>
      </div>
      {(isError || note) && <p role="status">{t('recommend.' + (isError ? 'bookmarkError' : note))}</p>}
      {!!ids.length && <div className={s.strip}>
        {ids.map(id => <button key={id} disabled={loading} title={t('recommend.remove', { id })}
          aria-label={t('recommend.remove', { id })} onClick={() => { changeSeeds(ids.filter(x => x !== id)); setNote(''); }}>
          <WorkThumbnail articleId={id} /><span>#{id}</span><X size={15} />
        </button>)}
      </div>}
      {missing.length > 0 && <p role="status">{t('recommend.missing', { ids: missing.join(', ') })}</p>}
    </section>
  );
}

function TermList({ terms, groups, corpus }: { terms: RecommendationTerm[]; groups: number; corpus: number }) {
  const { t } = useTranslation();
  const { input, update } = useExperiment();
  const { adjustments } = input;
  function adjust(next: TermAdjustment) {
    const rest = adjustments.filter(a => a.text !== next.text);
    if (next.weight !== 1 || next.required) rest.push(next);
    update({ adjustments: rest });
  }
  return (
    <aside className={s.terms}>
      <div className={s.row}>
        <h2>{t('recommend.terms')} <small>{terms.length}</small></h2>
        <button className={s.link} disabled={!adjustments.length} onClick={() => update({ adjustments: [] })}>
          <RotateCcw size={13} />{t('recommend.reset')}
        </button>
      </div>
      <p>{t('recommend.groups', { n: groups, total: corpus.toLocaleString() })}</p>
      <p>{t('recommend.hint')}</p>
      <div className={s.termList}>
        {terms.map(({ text, seedCount, groupCount, workCount }) => {
          const a = adjustments.find(a => a.text === text) ?? { text, required: false, weight: 1 };
          const enabled = a.weight !== 0;
          const name = t('recommend.required', { text });
          return <div key={text} className={s.term}>
            <label>
              <input type="checkbox" checked={enabled} aria-label={text}
                onChange={() => adjust({ text, weight: enabled ? 0 : 1, required: false })} />
              <span><strong>{text}</strong>
                <small>{t('recommend.frequency', { n: seedCount, groups: groupCount, total: workCount.toLocaleString() })}</small>
              </span>
            </label>
            <select disabled={!enabled} value={a.weight || 1} aria-label={t('recommend.weight', { text })}
              onChange={e => adjust({ ...a, weight: Number(e.target.value) })}>
              {[0.5, 1, 2, 3].map(w => <option value={w} key={w}>{w}×</option>)}
            </select>
            <button title={name} aria-label={name} aria-pressed={a.required} className={s.pin}
              onClick={() => adjust({ text, weight: a.weight || 1, required: !a.required })}>
              <Pin size={15} />
            </button>
          </div>;
        })}
      </div>
    </aside>
  );
}

export default function RecommendationPage() {
  const { t } = useTranslation();
  const { input, update } = useExperiment();
  const server = useAppStore(state => state.messageSearchServerUrl);
  const results = useRef<HTMLDivElement>(null);
  const identity = input.ids.join(',');
  const { data, isFetching, error, refetch } = useQuery({
    queryKey: ['recommend', server, identity, input],
    queryFn: ({ signal }) => recommendWorks(input, server, signal),
    enabled: input.ids.length > 0,
    placeholderData: (old, query) => query?.queryKey[1] === server && query.queryKey[2] === identity ? old : undefined,
    retry: false,
    staleTime: 60_000,
  });
  useEffect(() => {
    document.title = t('recommend.title') + ' - Violet';
    return () => { document.title = 'Violet'; };
  }, [t]);
  const status = isAxiosError(error) ? error.response?.status : 0;
  const problem = status === 501 || status === 404 ? 'unsupported' : status === 413 ? 'broad' : 'error';
  function page(offset: number) {
    update({ offset });
    results.current?.scrollIntoView({ block: 'start' });
  }

  return (
    <div className={s.lab}>
      <header className={s.heading}>
        <h1><Telescope size={23} />{t('recommend.title')}<span>{t('recommend.lab')}</span></h1>
        <p>{t('recommend.description')}</p>
      </header>
      <SeedPicker missing={data?.missingIds ?? []} />
      {error && <div className={s.notice} role="alert">
        {t('recommend.' + problem)}
        <button className={s.secondary} onClick={() => {
          if (status === 400 && input.adjustments.length) update({ adjustments: [] });
          else void refetch();
        }}>{t('recommend.retry')}</button>
      </div>}
      {!data && !error && <div className={s.notice} role="status">
        {isFetching ? t('recommend.analyzing') : t('recommend.start')}
      </div>}
      {data && !data.terms.length && <div role="status" className={s.notice}>{t('recommend.noTerms')}</div>}
      {!!data?.terms.length && <div className={s.workspace}>
        <TermList terms={data.terms} groups={data.seedGroups} corpus={data.corpusSize} />
        <section ref={results} className={s.results} aria-busy={isFetching}>
          <div className={s.row}>
            <h2>{t('recommend.results', { n: data.total.toLocaleString() })}</h2>
            <small role="status">{isFetching ? t('recommend.analyzing') :
              t(data.reused ? 'recommend.cached' : 'recommend.fresh', { ms: data.elapsedMs.toFixed(1) })}</small>
          </div>
          <div className={s.controls}>
            <div className={s.methods}>
              {(['distinctive', 'coverage'] as const).map(method =>
                <button key={method} aria-pressed={input.method === method} onClick={() => update({ method })}>
                  {t('recommend.' + method)}
                </button>)}
            </div>
            <label>{t('recommend.minimum')}
              <select value={input.minMatches} onChange={e => update({ minMatches: Number(e.target.value) })}>
                {Array.from({ length: Math.max(input.minMatches, data.terms.length) }, (_, i) =>
                  <option value={i + 1} key={i}>{i + 1}</option>)}
              </select>
            </label>
            <label><input type="checkbox" checked={input.nearby} onChange={e => update({ nearby: e.target.checked })} />
              {t('recommend.nearby')}
            </label>
            {!!input.excludeIds.length && <button className={s.link} onClick={() => update({ excludeIds: [] })}>
              <RotateCcw size={14} />{t('recommend.restore', { n: input.excludeIds.length })}
            </button>}
          </div>
          <p>{t('recommend.' + input.method + 'Help')} {t('recommend.score')}</p>
          {!data.results.length && <div className={s.notice}>{t('recommend.noResults')}</div>}
          <div className={s.grid}>
            {data.results.map(work => <RecommendationResult key={work.articleId} work={work} terms={data.terms}
              onAdd={input.ids.length < MAX_SEEDS ? () => changeSeeds([...input.ids, work.articleId]) : undefined}
              onExclude={input.excludeIds.length < 5000 ? () => update({
                excludeIds: [...input.excludeIds, work.articleId],
                offset: input.offset > 0 && data.results.length === 1 ? input.offset - input.limit : input.offset,
              }) : undefined} />)}
          </div>
          {(data.total > input.limit || input.offset > 0) && <div className={s.pages}>
            <button disabled={isFetching || !input.offset} onClick={() => page(input.offset - input.limit)}>
              <ChevronLeft size={16} />{t('home.prev')}
            </button>
            {input.offset / input.limit + 1} / {Math.ceil(data.total / input.limit)}
            <button disabled={isFetching || input.offset + input.limit >= data.total} onClick={() => page(input.offset + input.limit)}>
              {t('home.next')}<ChevronRight size={16} />
            </button>
          </div>}
        </section>
      </div>}
    </div>
  );
}
