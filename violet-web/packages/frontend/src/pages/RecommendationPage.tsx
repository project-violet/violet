import { Fragment, startTransition, useOptimistic, useMemo, useEffect, useLayoutEffect, useRef, useState, type CSSProperties } from 'react';
import { useInfiniteQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Link, useLocation, useNavigate } from 'react-router';
import { isAxiosError } from 'axios';
import { Bookmark, ChevronDown, CircleHelp, Columns2, GalleryHorizontal, Grid3X3, LayoutGrid, PanelLeftClose, PanelLeftOpen, Pin, Plus, RotateCcw, SlidersHorizontal, X, ZoomIn } from 'lucide-react';
import { MAX_DIALOGUES } from '@violet-web/shared';
import { dialogueValue, initial, MAX_SEEDS, validId, readRecommendationUrl, recommendationUrl, type Display } from './recommendation-url';
import type { RecommendationRequest, RecommendationResponse, RecommendationTerm, TermAdjustment } from '@violet-web/shared';
import { getBookmarkArticles } from '../api/bookmarks';
import { recommendWorks } from '../api/message-search';
import { SearchHistoryInput } from '../components/message-search/SearchHistoryInput';
import { useRecordMessageSearchHistory } from '../hooks/useMessageSearchHistory';
import { useBookmarkGroups } from '../hooks/useBookmarks';
import { useMediaQuery } from '../hooks/useMediaQuery';
import { useAppStore } from '../stores/app-store';
import { InfiniteScroll } from '../components/common/InfiniteScroll';
import { Pagination } from '../components/common/Pagination';
import { WorkThumbnail } from '../components/common/WorkThumbnail';
import { RecommendationResult } from '../components/recommendations/RecommendationResult';
import s from './RecommendationPage.module.css';

function useRecommendationState() {
  const location = useLocation();
  const navigate = useNavigate();
  const prefs = useAppStore.getState();
  const current = readRecommendationUrl(location.search, location.hash, {
    view: prefs.recommendationView, width: prefs.recommendationWidth, zoom: prefs.recommendationZoom,
  });

  // Router navigation is deferred. Keep controlled checkboxes and sliders
  // responsive while the URL change commits, including rapid key repeats.
  const [{ input, display }, preview] = useOptimistic(current);
  function commit(next: typeof current, replace: boolean, keepScroll: boolean) {
    const url = recommendationUrl(next.input, next.display);
    startTransition(() => {
      preview(next);
      navigate(url, { replace, state: { keepScroll } });
    });
  }

  function update(patch: Partial<RecommendationRequest>, replace = false) {
    const next = { ...input, offset: 0, ...patch };
    if (patch.ids || 'dialogue' in patch) next.limit = initial.limit;
    const keepScroll = patch.offset === undefined && !('dialogue' in patch) && !patch.ids;
    commit({ input: next, display: { ...display, selected: {}, unfolded: [] } }, replace, keepScroll);
  }

  function show(patch: Partial<Display>) {
    if (patch.view) prefs.setRecommendationView(patch.view);
    if (patch.width) prefs.setRecommendationWidth(patch.width);
    if (patch.zoom !== undefined) prefs.setRecommendationZoom(patch.zoom);
    commit({ input, display: { ...display, ...patch } }, true, true);
  }

  function changeSeeds(ids: number[]) {
    const next = Array.from(new Set(ids)).slice(0, MAX_SEEDS - Number(!!input.dialogue));
    if (!next.length && !input.dialogue) return update(initial);
    if (next.length === input.ids.length && next.every((id, i) => input.ids[i] === id)) return;
    update({ ids: next, adjustments: [], excludeIds: input.excludeIds.filter(id => !next.includes(id)) });
  }

  return { input, display, update, show, changeSeeds };
}

type State = ReturnType<typeof useRecommendationState>;

function SeedPicker({ data, state }: { data?: RecommendationResponse; state: State }) {
  const { t } = useTranslation();
  const { input: { ids, dialogue, nearby }, update, changeSeeds, display, show } = state;
  const { missingIds: missing = [], scenes = [] } = data ?? {};
  const phrases = dialogue ? [dialogue].flat() : [];
  const maxManual = MAX_SEEDS - Number(!!dialogue);
  const { data: groups, isError } = useBookmarkGroups();
  const [text, setText] = useState('');
  const [group, setGroup] = useState('');
  const [note, setNote] = useState('');
  const [loading, setLoading] = useState(false);
  const expanded = display.seedsOpen ?? false;
  const record = useRecordMessageSearchHistory('recommend');
  function submit(value: string) {
    if (loading) return;
    if (/[가-힣]/.test(value)) {
      const q = value.trim().replace(/^[^가-힣\dA-Za-z]+|[^가-힣\dA-Za-z]+$/g, '').replace(/\s+/g, ' ');
      if (!/^[가-힣]{2,100}$/.test(q.replace(/ /g, ''))) return setNote('dialogueInvalid');
      if (ids.length >= MAX_SEEDS) return setNote('reserve');
      if (phrases.some(p => p.replace(/ /g, '') === q.replace(/ /g, ''))) return setNote('duplicateDialogue');
      if (phrases.length >= MAX_DIALOGUES) return setNote('dialogueLimit');
      record.mutate(q);
      update({ dialogue: dialogueValue([...phrases, q]), nearby: dialogue ? nearby : true, adjustments: [], excludeIds: [] });
      setText(''); setNote('');
      return;
    }
    const values = value.trim().split(/[\s,]+/).map(v => /^#?\d+$/.test(v) ? Number(v.replace('#', '')) : NaN);
    if (!values.every(validId)) return setNote('invalid');
    const next = [...new Set([...ids, ...values])];
    if (next.length > maxManual) return setNote(dialogue ? 'reserve' : 'limit');
    changeSeeds(next); setText(''); setNote('');
  }

  function removeDialogue(index: number) {
    const remaining = phrases.filter((_, i) => i !== index);
    update(!remaining.length && !ids.length ? initial : {
      dialogue: dialogueValue(remaining), nearby: !!remaining.length && nearby, adjustments: [],
    });
    setNote('');
  }

  const isDialogue = /[가-힣]/.test(text);

  async function importGroup() {
    const url = window.location.href;
    setLoading(true);
    try {
      const rows = await getBookmarkArticles(Number(group));
      if (window.location.href !== url) return;
      const added = rows.map(r => Number(r.Article)).filter(validId);
      const all = Array.from(new Set([...ids, ...added]));
      setNote(!added.length ? 'emptyGroup' : all.length > maxManual ? 'truncated' : '');
      changeSeeds(all);
    } catch {
      setNote('bookmarkError');
    } finally {
      setLoading(false);
    }
  }

  return (
    <section className={s.seeds}>
      <div className={s.sources}>
        <form onSubmit={e => { e.preventDefault(); submit(text); }}>
          <div className={s.history}>
            <SearchHistoryInput scope="recommend" value={text} onChange={setText}
              placeholder={t('recommend.ids')} onSelect={submit} />
          </div>
          <button className={s.primary} disabled={!text.trim() || loading}>
            {isDialogue ? t(dialogue ? 'recommend.andAdd' : 'recommend.find') : <><Plus size={16} />{t('recommend.add')}</>}
          </button>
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
        {(!!ids.length || !!dialogue) && <div className={s.selection}>
          <button className={s.toggle} aria-expanded={expanded} onClick={() => show({ seedsOpen: !expanded })}>
            {t('recommend.seeds')} <span>{ids.length + scenes.length} / {MAX_SEEDS}</span><ChevronDown size={15} />
          </button>
          <button className={s.icon} title={t('recommend.clear')} aria-label={t('recommend.clear')}
            disabled={loading} onClick={() => {
              update(initial); setNote(''); setText(''); setGroup('');
            }}><RotateCcw size={16} /></button>
        </div>}
      </div>
      {dialogue && <div className={s.dialogue}>
        {phrases.map((phrase, i) => <Fragment key={phrase}>
          {i > 0 && <span>{t('recommend.and')}</span>}
          <button onClick={() => removeDialogue(i)}
            aria-label={t('recommend.clearDialogue') + (phrases.length > 1 ? ' ' + phrase : '')}
            title={t('recommend.clearDialogue')}>
            <span>{phrase}</span><X size={14} />
          </button>
        </Fragment>)}
        {data && <span>{data.dialogueCount
          ? t('recommend.sceneCount', { n: scenes.length, total: data.dialogueCount.toLocaleString() })
          : t(phrases.length > 1 ? 'recommend.noIntersection' : 'recommend.noDialogue')}</span>}
      </div>}
      {(isError || note) && <p role="status">{t('recommend.' + (isError ? 'bookmarkError' : note), { max: note === 'dialogueLimit' ? MAX_DIALOGUES : maxManual })}</p>}
      {!!(ids.length + scenes.length) && expanded && <div className={s.strip}>
        {scenes.flatMap(({ articleId, page, otherPages = [] }) =>
          [page, ...otherPages].sort((a, b) => a - b).map(p =>
            <Link key={articleId + '-' + p} to={'/viewer/' + articleId + '?page=' + (p + 1)}>
              <WorkThumbnail articleId={articleId} /><span>#{articleId} · p{p + 1}</span>
            </Link>))}
        {ids.map(id => <button key={id} disabled={loading} title={t('recommend.remove', { id })}
          aria-label={t('recommend.remove', { id })} onClick={() => { changeSeeds(ids.filter(x => x !== id)); setNote(''); }}>
          <WorkThumbnail articleId={id} /><span>#{id}</span><X size={15} />
        </button>)}
      </div>}
      {missing.length > 0 && <p role="status">{t('recommend.missing', { ids: missing.join(', ') })}</p>}
    </section>
  );
}

function TermList({ terms, state }: { terms: RecommendationTerm[]; state: State }) {
  const { t } = useTranslation();
  const { input, update, show } = state;
  const { adjustments } = input;
  function adjust(next: TermAdjustment) {
    const rest = adjustments.filter(a => a.text !== next.text);
    if (next.weight !== 1 || next.required) rest.push(next);
    update({ adjustments: rest });
  }
  return (
    <aside className={s.terms} aria-label={t('recommend.terms')}>
      <div className={s.termHeader}>
        <button className={s.toggle} aria-expanded="true" onClick={() => show({ panel: false })}>
          <PanelLeftClose size={17} />{t('recommend.terms')} <span>{terms.length}</span>
        </button>
        <button className={s.icon} title={t('recommend.reset')} aria-label={t('recommend.reset')}
          disabled={!adjustments.length} onClick={() => update({ adjustments: [] })}>
          <RotateCcw size={15} />
        </button>
      </div>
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
                <small title={t('recommend.frequency', { n: seedCount, groups: groupCount, total: workCount.toLocaleString() })}>
                  {t('recommend.counts', { n: seedCount, total: workCount.toLocaleString() })}
                </small>
              </span>
            </label>
            <select disabled={!enabled} value={a.weight || 1} aria-label={t('recommend.weight', { text })}
              onChange={e => adjust({ ...a, weight: Number(e.target.value) })}>
              {[0.5, 1, 2, 3].map(w => <option value={w} key={w}>{w}×</option>)}
            </select>
            <button title={name} aria-label={name} aria-pressed={a.required} className={s.icon}
              onClick={() => adjust({ text, weight: a.weight || 1, required: !a.required })}>
              <Pin size={15} />
            </button>
          </div>;
        })}
      </div>
    </aside>
  );
}

function ViewControls({ state }: { state: State }) {
  const { t } = useTranslation();
  const { display: { view, width, zoom }, show } = state;
  return (
    <div className={s.views} data-view={view}>
      <div className={s.modes} role="group" aria-label={t('recommend.view')}>
        {([['gallery', LayoutGrid], ['pair', Columns2], ['strip', GalleryHorizontal], ['compact', Grid3X3]] as const).map(([mode, Icon]) =>
          <button key={mode} title={t('recommend.' + mode)} aria-label={t('recommend.' + mode)}
            aria-pressed={view === mode} onClick={() => show({ view: mode })}>
            <Icon size={16} /><span>{t('recommend.' + mode)}</span>
          </button>)}
      </div>
      {view !== 'pair' && <input type="range" min={250} max={650} step={10} value={width}
        title={t('recommend.size')} aria-label={t('recommend.size')}
        onChange={e => show({ width: e.target.valueAsNumber })} />}
      <button className={s.icon + ' ' + s.zoom} title={t('recommend.zoom')} aria-label={t('recommend.zoom')}
        aria-pressed={zoom} onClick={() => show({ zoom: !zoom })}><ZoomIn size={17} /></button>
    </div>
  );
}

export default function RecommendationPage() {
  const { t } = useTranslation();
  const state = useRecommendationState();
  const { input, update, changeSeeds, display, show } = state;
  const { view, width, panel } = display;
  const server = useAppStore(state => state.messageSearchServerUrl);
  const infinite = useAppStore(state => state.scrollMode === 'infinite');
  const grid = useRef<HTMLDivElement>(null);
  const compact = useMediaQuery('(max-width: 1199px), (max-height: 540px)');
  const [filters, setFilters] = useState(false);
  const [help, setHelp] = useState(false);
  const termsOpen = panel ?? !compact;
  const identity = JSON.stringify([input.dialogue, input.ids]);
  const { data: response, isFetching, error, refetch, isPlaceholderData, hasNextPage, fetchNextPage, isFetchNextPageError } = useInfiniteQuery({
    queryKey: ['recommend', server, identity, input, infinite],
    initialPageParam: input.offset,
    queryFn: ({ signal, pageParam }) => recommendWorks({ ...input, offset: pageParam }, server, signal),
    getNextPageParam: (last, _, offset) => {
      const next = offset + input.limit;
      return infinite && last.results.length && next < last.total ? next : undefined;
    },
    enabled: !!input.dialogue || input.ids.length > 0,
    placeholderData: (old, query) => query?.queryKey[1] === server && query.queryKey[2] === identity ? old : undefined,
    retry: false,
    staleTime: 60_000,
  });
  const data = useMemo(() => {
    if (!response) return undefined;
    const first = response.pages[0];
    return response.pages.length === 1 ? first : { ...first, results: response.pages.flatMap(p => p.results) };
  }, [response]);
  useEffect(() => {
    document.title = t('nav.recommendations') + ' - Violet';
    return () => { document.title = 'Violet'; };
  }, [t]);
  useEffect(() => {
    if (data && !isPlaceholderData && input.offset > 0 && input.offset >= data.total) {
      update({ offset: Math.max(0, Math.ceil(data.total / input.limit) - 1) * input.limit }, true);
    }
  }, [data, isPlaceholderData, input.offset, input.limit, update]);

  // Let CSS place the next card in the shortest column, including after
  // images load or a full-width strip opens. Keep DOM order and card state.
  useLayoutEffect(() => {
    const node = grid.current;
    if (!node) return;
    const layout = getComputedStyle(node);
    const step = parseFloat(layout.gridAutoRows);
    const gap = parseFloat(layout.columnGap);
    const observer = new ResizeObserver(entries => {
      for (const entry of entries) {
        const height = entry.borderBoxSize[0].blockSize;
        (entry.target as HTMLElement).style.gridRowEnd = 'span ' + Math.ceil((height + gap) / step);
      }
    });
    for (const card of node.children) observer.observe(card, { box: 'border-box' });
    return () => observer.disconnect();
  }, [data?.results, compact]);

  const status = isAxiosError(error) ? error.response?.status : 0;
  const problem = status === 501 || status === 404 ? 'unsupported' : status === 413 ? 'broad' : 'error';
  function page(index: number) {
    update({ offset: index * input.limit });
  }

  return (
    <div className={s.lab + ' recommendationsFill'}>
      <SeedPicker state={state} data={data} />
      {error && <div className={s.notice} role="alert">
        {t('recommend.' + problem)}
        <button className={s.secondary} onClick={() => {
          if (status === 400 && input.adjustments.length) update({ adjustments: [] });
          else if (isFetchNextPageError) void fetchNextPage();
          else void refetch();
        }}>{t('recommend.retry')}</button>
      </div>}
      {!data && !error && <div className={s.notice} role="status">
        {isFetching ? t('recommend.analyzing') : t('recommend.start')}
      </div>}
      {data && !data.terms.length && (input.ids.length > 0 || data.dialogueCount > 0) &&
        <div role="status" className={s.notice}>{t('recommend.noTerms')}</div>}
      {!!data?.terms.length && <div className={s.workspace}>
        {termsOpen && <TermList terms={data.terms} state={state} />}
        <section className={s.results} aria-busy={isFetching}>
          <div className={s.toolbar}>
            {!termsOpen && <button className={s.toggle} aria-expanded="false"
              onClick={() => { show({ panel: true }); setFilters(false); }}>
              <PanelLeftOpen size={17} />{t('recommend.terms')} <span>{data.terms.length}</span>
            </button>}
            <h2 role="status">{t('recommend.results', { n: data.total.toLocaleString() })}</h2>
            {!!input.excludeIds.length && <button className={s.restore} onClick={() => update({ excludeIds: [] })}>
              <RotateCcw size={14} />{t('recommend.restore', { n: input.excludeIds.length })}
            </button>}
            <ViewControls state={state} />
            <button className={s.icon + ' ' + s.filterToggle} aria-expanded={filters}
              aria-label={t('recommend.filters')} title={t('recommend.filters')} onClick={() => setFilters(!filters)}>
              <SlidersHorizontal size={17} />
            </button>
            <div className={s.controls} data-open={filters}>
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
              <button className={s.icon} aria-expanded={help} aria-label={t('recommend.help')}
                title={t('recommend.help')} onClick={() => setHelp(!help)}><CircleHelp size={17} /></button>
            </div>
          </div>
          {help && <div className={s.help}>
            <p>{t('recommend.' + input.method + 'Help')} {t('recommend.score')}</p>
            <p>{t('recommend.hint')}</p>
            <p>{t('recommend.groups', { n: data.seedGroups, total: data.corpusSize.toLocaleString() })} · {t(data.reused ? 'recommend.cached' : 'recommend.fresh', { ms: data.elapsedMs.toFixed(1) })}</p>
          </div>}
          {!data.results.length && <div className={s.notice}>{t('recommend.noResults')}</div>}
          {infinite && input.offset > 0 && <button className={s.secondary} disabled={isFetching}
            onClick={() => page(input.offset / input.limit - 1)}>{t('home.prev')}</button>}
          <InfiniteScroll hasMore={infinite && !!hasNextPage && !error && !isPlaceholderData}
            loading={infinite && isFetching} onLoadMore={() => void fetchNextPage()}>
            <div ref={grid} className={s.grid} data-view={view} style={{ '--scene-width': width + 'px' } as CSSProperties}>
              {data.results.map(work => <RecommendationResult key={work.articleId} work={work} terms={data.terms} display={display} show={show}
                onAdd={input.ids.length < MAX_SEEDS - Number(!!input.dialogue) ? () => changeSeeds([...input.ids, work.articleId]) : undefined}
                onExclude={input.excludeIds.length < 5000 ? () => update({
                  excludeIds: [...input.excludeIds, work.articleId],
                  offset: input.offset > 0 && data.results.length === 1 ? input.offset - input.limit : input.offset,
                }) : undefined} />)}
            </div>
          </InfiniteScroll>
          {!infinite && <Pagination page={input.offset / input.limit} totalPages={Math.ceil(data.total / input.limit)}
            disabled={isFetching} onPage={page} />}
        </section>
      </div>}
    </div>
  );
}
