import { useEffect, useMemo, useRef, useState, type CSSProperties } from 'react';
import { useLocation, useNavigate, useSearchParams } from 'react-router';
import { useTranslation } from 'react-i18next';
import {
  ArrowDown,
  Bookmark,
  Check,
  ChevronDown,
  ChevronUp,
  Layers,
  Map as MapIcon,
  Maximize2,
  Minimize2,
  RotateCw,
  ScanSearch,
  PenTool,
  X,
} from 'lucide-react';
import type { ArtistView, MapQuery, TagAtlas } from '@violet-web/shared';
import { useAppStore } from '../stores/app-store';
import { useIsMobile } from '../hooks/useMediaQuery';
import { useBookmarkCounts, useMapArtists, useTagAtlas, useTagMapStatus, useMapResults } from '../hooks/useTagMap';
import { LoadingSpinner } from '../components/common/LoadingSpinner';
import { SearchResultGrid } from '../components/search/SearchResultGrid';
import { TagCanvas, type TagCanvasHandle } from '../components/tag-map/TagCanvas';
import { MapSelection, Evidence } from '../components/tag-map/MapSelection';
import { makeTagLookup, readSelection, toggleId, writeSelection } from '../components/tag-map/model';
import { buildTaste } from '../components/tag-map/taste';
import { TasteSummary } from '../components/tag-map/TasteSummary';
import { ArtistTabs, SimilarArtists } from '../components/tag-map/ArtistResults';
import { ArtistBrowse, ArtistPicker, ArtistProfile } from '../components/tag-map/ArtistPanel';
import { artistTaste, compareProfiles } from '../components/tag-map/artists';
import { MapSearch } from '../components/tag-map/MapSearch';
import { MapWorkDialog } from '../components/tag-map/MapWorkDialog';
import styles from './TagMapPage.module.css';

export default function TagMapPage() {
  const { t } = useTranslation();
  const status = useTagMapStatus();
  const map = useTagAtlas(!!status.data);
  if (status.isLoading || map.isLoading) return <LoadingSpinner />;
  if (!status.data || !map.data)
    return (
      <div className={styles.empty}>
        <MapIcon size={36} />
        <h2>{t('nav.tagMap')}</h2>
        <p>{t(status.error || map.error ? 'tagMap.error' : 'tagMap.unavailable')}</p>
        <button onClick={() => (status.data ? map.refetch() : status.refetch())}>
          <RotateCw size={16} />
          {t('tagMap.retry')}
        </button>
      </div>
    );
  return <Explorer atlas={map.data} canArtists={!!status.data.artists} workDetails={!!status.data.workDetails} canTaste={!!status.data.taste} search={!!status.data.search} />;
}

function Explorer({ atlas, workDetails, canTaste, search, canArtists }: {
  atlas: TagAtlas; workDetails: boolean; canTaste: boolean; search: boolean; canArtists: boolean;
}) {
  const { t } = useTranslation();
  const [params, setParams] = useSearchParams();
  const artistMode = canArtists && params.has('artist');
  const artist = artistMode ? params.get('artist')?.trim() || undefined : undefined;
  const requestedView = params.get('view');
  const view: ArtistView = artist && (requestedView === 'similar' || requestedView === 'artists') ? requestedView : 'works';
  const personal = !artistMode && canTaste && params.get('taste') === '1';
  const comparingTaste = !!artist && params.get('taste') === '1';
  const versus = artist && !comparingTaste ? params.get('vs')?.trim() || undefined : undefined;
  const yearValue = Number(params.get('year'));
  const year = artist && Number.isInteger(yearValue) && yearValue >= 1900 && yearValue <= 2100 ? yearValue : undefined;
  const scope = { artist, year };
  const bookmarks = useBookmarkCounts(personal || comparingTaste);
  const navigate = useNavigate();
  const { state } = useLocation();
  const work = params.get('work') ?? '';
  const workId = workDetails && /^[1-9]\d{0,11}$/.test(work) ? Number(work) : null;
  const depth = workId ? state?.mapDepth ?? 0 : 0;
  function openWork(id: number) {
    const next = new URLSearchParams(params);
    next.set('work', String(id));
    setParams(next, { state: { keepScroll: true, mapDepth: depth + 1, fromLink: state?.fromLink || (!!workId && !depth) } });
  }
  function closeWork() {
    if (depth && !state?.fromLink) navigate(-depth);
    else {
      const next = new URLSearchParams(params);
      next.delete('work');
      setParams(next, { replace: true, state: { keepScroll: true } });
    }
  }
  const mobile = useIsMobile();
  const { points, groups } = atlas;
  const { resolve, total } = useMemo(() => makeTagLookup(atlas), [atlas]);
  const query = useMemo(() => {
    const q = readSelection(params, atlas, resolve);
    if (search) return q;
    return { ...q, tags: q.tags.slice(0, 1), groups: [], sort: 'latest' as const, hideSaved: false };
  }, [params, atlas, resolve, search]);
  const selected = query.tags.at(-1);
  const point = selected !== undefined ? points[selected] : null;
  const groupId = query.groups.at(-1) ?? point?.[2];
  const group = groupId === undefined ? null : groups[groupId];
  const count = query.tags.length + query.groups.length;
  const language = useAppStore((s) => s.contentLanguage);
  const excluded = useAppStore((s) => s.excludedTags);
  const [allLanguages, setAllLanguages] = useState(false);
  const filter = { language: allLanguages ? 'all' : language, exclude: excluded };
  const directory = useMapArtists(artistMode, filter);
  const author = useMapArtists(!!artist, filter, scope);
  const other = useMapArtists(!!versus, filter, { artist: versus });
  const profile = author.data?.profile;
  const savedTaste = useMemo(() => (personal || comparingTaste) && bookmarks.data
    ? buildTaste(atlas, bookmarks.data) : null, [atlas, personal, comparingTaste, bookmarks.data]);
  const taste = useMemo(() => artist ? artistTaste(atlas, profile) : savedTaste,
    [atlas, artist, profile, savedTaste]);
  const comparison = useMemo(() => {
    const second = comparingTaste ? savedTaste : versus ? artistTaste(atlas, other.data?.profile) : null;
    return taste && second ? compareProfiles(taste, second) : undefined;
  }, [taste, comparingTaste, savedTaste, versus, atlas, other.data]);
  const hasPanel = !!(count || taste || artistMode);
  const works = useMapResults(query, filter, search, scope, view);
  const first = works.data?.pages[0];
  const links = first?.links ?? [];
  const results = useMemo(() => {
    const items = works.data?.pages.flatMap(page => page.items) ?? [];
    return new Map(items.map(item => [item.article.Id, item]));
  }, [works.data]);
  const canvasRef = useRef<TagCanvasHandle>(null);
  const resultRef = useRef<HTMLElement>(null);
  const sheetRef = useRef<HTMLDivElement>(null);
  const panelRef = useRef<HTMLElement>(null);
  const [preview, setPreview] = useState(-1);
  const [expanded, setExpanded] = useState(false);
  const [wide, setWide] = useState(false);
  const [layers, setLayers] = useState({ outlines: true, names: true, lines: true });
  const [siblings, setSiblings] = useState(false);
  const dragY = useRef<number | null>(null);
  const suppressClick = useRef(false);
  const tint = (id: number) => ({ '--hue': groups[id].hue }) as CSSProperties;
  function switchMode(mode: 'all' | 'taste' | 'artist', name = '') {
    if ((mode === 'artist' && artistMode && (artist ?? '') === name) ||
        (mode === 'taste' && personal) || (mode === 'all' && !personal && !artistMode)) return;
    const next = new URLSearchParams(params);
    for (const key of ['taste', 'artist', 'vs', 'year', 'view']) next.delete(key);
    if (!count) {
      next.delete('sort');
      next.delete('hideSaved');
    }
    if (mode === 'taste') next.set('taste', '1');
    if (mode === 'artist') next.set('artist', name);
    setParams(next, { state: { keepScroll: true } });
  }
  function compare(name?: string, withTaste?: boolean) {
    const next = new URLSearchParams(params);
    next.delete('vs');
    next.delete('taste');
    if (name) next.set('vs', name);
    if (withTaste) next.set('taste', '1');
    setParams(next, { replace: true, state: { keepScroll: true } });
    if (mobile) setExpanded(true);
  }
  function selectYear(value?: number) {
    const next = new URLSearchParams(params);
    if (value) next.set('year', String(value));
    else next.delete('year');
    setParams(next, { state: { keepScroll: true } });
  }
  useEffect(() => {
    setWide(false);
    setExpanded(false);
    setPreview(-1);
    panelRef.current?.scrollTo(0, 0);
    sheetRef.current?.scrollTo(0, 0);
  }, [artistMode, artist, year]);
  function update(patch: Partial<MapQuery>) {
    const changed = !!(patch.tags || patch.groups);
    const updated = { ...query, ...patch };
    if (changed) {
      setPreview(-1);
      setExpanded(false);
      setSiblings(false);
      setWide(false);
      panelRef.current?.scrollTo(0, 0);
      sheetRef.current?.scrollTo(0, 0);
      if (updated.tags.length + updated.groups.length !== 1) canvasRef.current?.reset();
    }
    const next = writeSelection(params, atlas, updated);
    if (changed && view === 'artists') next.delete('view');
    setParams(next, { replace: !changed, state: { keepScroll: true } });
  }
  function select(id: number) {
    update({ tags: search ? toggleId(query.tags, id) : [id] });
  }
  function focusGroup(id: number) {
    if (!search) {
      select(groups[id].members[0]);
      return;
    }
    const adding = !query.groups.includes(id);
    update({ groups: toggleId(query.groups, id) });
    if (adding && count === 0) canvasRef.current?.focusGroup(id);
  }
  function chooseView(nextView: ArtistView) {
    if (view === nextView) return;
    const next = new URLSearchParams(params);
    if (nextView === 'works') next.delete('view');
    else next.set('view', nextView);
    if (!count && nextView === 'works') next.delete('sort');
    setParams(next, { state: { keepScroll: true } });
  }
  function showArtist(name: string) {
    setWide(false);
    setExpanded(false);
    setParams({ artist: name });
  }
  function compareFromResults(name: string) {
    compare(name);
    panelRef.current?.scrollTo(0, 0);
    sheetRef.current?.scrollTo(0, 0);
    if (!mobile) panelRef.current?.scrollIntoView({ block: 'start' });
  }
  function reveal() {
    if (mobile) setExpanded(true);
    if (wide) setWide(false);
    requestAnimationFrame(() => resultRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' }));
  }
  useEffect(() => {
    if (mobile && !expanded) sheetRef.current?.scrollTo(0, 0);
  }, [mobile, expanded, selected, groupId, count]);
  useEffect(() => {
    function escape(e: KeyboardEvent) {
      if (e.key === 'Escape' && !workId) {
        setWide(false);
        setExpanded(false);
      }
    }
    window.addEventListener('keydown', escape);
    return () => window.removeEventListener('keydown', escape);
  }, [workId]);
  const pickArtist = (name: string) => switchMode('artist', name);
  const artistData = artist ? author : directory;
  const allLanguagesToggle = language !== 'all' && (
    <label>
      <input type="checkbox" checked={allLanguages} onChange={e => setAllLanguages(e.target.checked)} />
      {t('tagMap.all')}
    </label>
  );
  return (
    <section className={styles.page} data-wide={wide || !hasPanel} aria-label={t('nav.tagMap')}>
      <div className={styles.toolbar}>
        <div className={styles.toolbarInfo}>
          {canTaste && <div className={styles.modes} role="group" aria-label={t('nav.tagMap')}>
            <button aria-pressed={!personal && !artistMode} onClick={() => switchMode('all')}>
              <MapIcon size={15} />{t('artistMap.all')}
            </button>
            <button aria-pressed={personal} onClick={() => switchMode('taste')}>
              <Bookmark size={15} />{t('tagMap.taste')}
            </button>
            {canArtists && <button aria-pressed={artistMode} onClick={() => switchMode('artist', artist)}>
              <PenTool size={15} />{t('artistMap.mode')}
            </button>}
          </div>}
          <small className={styles.stats}>
            {artistMode
              ? directory.data?.directory && t('artistMap.size', { n: directory.data.directory.length })
              : taste ? t('tagMap.tasteStats', { n: taste.matched, total: taste.total, tags: taste.priority.length })
              : t('tagMap.stats', { tags: total, groups: groups.length })}
          </small>
        </div>
        {artistMode && <div className={styles.artistBar}>
          <ArtistPicker directory={directory.data?.directory ?? []}
            label={t(directory.isLoading ? 'tagMap.loading' : 'artistMap.search')} onArtist={pickArtist} />
          {artist && <button className={styles.artistChip} onClick={() => switchMode('artist')}
            aria-label={t('artistMap.clear')}><span>{artist}{year && ' · ' + year}</span><X size={14} /></button>}
          {allLanguagesToggle}
        </div>}
        <div className={styles.searchTools}>
          <MapSearch atlas={atlas} filter={filter} onPick={select} onGroup={focusGroup} onWork={workDetails ? openWork : undefined} />
          {hasPanel && (
            <button
              className={styles.icon}
              aria-label={t(wide ? 'tagMap.shrink' : 'tagMap.expand')}
              title={t(wide ? 'tagMap.shrink' : 'tagMap.expand')}
              onClick={() => setWide(!wide)}
            >
              {wide ? <Minimize2 size={18} /> : <Maximize2 size={18} />}
            </button>
          )}
        </div>
      </div>
      <div className={styles.layout} data-expanded={expanded}>
        <div className={styles.stage}>
          <TagCanvas
            ref={canvasRef}
            atlas={atlas}
            taste={taste}
            sharedTags={comparison?.common}
            active={selected}
            selection={search ? query : undefined}
            onGroup={focusGroup}
            preview={preview}
            related={links.map(([i]) => i)}
            onPick={select}
            {...layers}
          />
          {taste && (
            <div className={styles.legend} aria-label={t('tagMap.lift')} role="group">
              {['0', '<1×', '1×', '2×', '4×+'].map((label, i) => (
                <span key={label}><i style={{ background: 'var(--taste-' + i + ')' }} />{label}</span>
              ))}
            </div>
          )}
          {artistMode && !artist && !count && (
            <div className={styles.tasteMessage}>{t('artistMap.prompt')}</div>
          )}
          {personal && !taste && (
            <div className={styles.tasteMessage} role="status">
              {bookmarks.isError ? (
                <>{t('tagMap.error')} <button onClick={() => bookmarks.refetch()}>{t('tagMap.retry')}</button></>
              ) : t(bookmarks.isLoading ? 'tagMap.loading' : bookmarks.data?.total ? 'tagMap.noMatched' : 'tagMap.noBookmarks')}
            </div>
          )}
          <div className={styles.layers}>
            {(Object.keys(layers) as (keyof typeof layers)[]).map((key) => (
              <button
                key={key}
                aria-pressed={layers[key]}
                onClick={() => setLayers({ ...layers, [key]: !layers[key] })}
              >
                <span>{layers[key] && <Check size={11} strokeWidth={3} />}</span>
                {t('tagMap.' + key)}
              </button>
            ))}
          </div>
        </div>
        <div className={styles.sheet} ref={sheetRef}>
          <button
            className={styles.handle}
            aria-expanded={expanded}
            aria-label={t('tagMap.sheet')}
            onPointerDown={(e) => {
              dragY.current = e.clientY;
              suppressClick.current = false;
              e.currentTarget.setPointerCapture(e.pointerId);
            }}
            onPointerCancel={() => {
              dragY.current = null;
            }}
            onPointerUp={(e) => {
              if (dragY.current === null) return;
              const dy = e.clientY - dragY.current;
              if (Math.abs(dy) > 20) {
                setExpanded(dy < 0);
                suppressClick.current = true;
              }
              dragY.current = null;
            }}
            onClick={() => {
              if (!suppressClick.current) setExpanded(!expanded);
              suppressClick.current = false;
            }}
          >
            <span />
            {expanded ? <ChevronDown size={15} /> : <ChevronUp size={15} />}
          </button>
          <aside ref={panelRef} className={styles.panel} style={groupId !== undefined ? tint(groupId) : undefined}>
            {artistMode && <>
              {artistData.isError || directory.isError ? <div role="status">
                {t('tagMap.error')} <button className={styles.primary} onClick={() => {
                  if (directory.isError) directory.refetch();
                  if (artist && author.isError) author.refetch();
                }}>{t('tagMap.retry')}</button>
              </div> : artistData.isLoading ? <LoadingSpinner /> :
                !artist && directory.data ? <ArtistBrowse data={directory.data} onArtist={pickArtist} /> :
                profile && author.data ? (
                  <ArtistProfile key={profile.name} profile={profile} directory={directory.data?.directory ?? []}
                    atlas={atlas} view={view} year={year} comparison={comparison}
                    versus={versus} comparingTaste={comparingTaste}
                    compareMessage={t(comparingTaste
                      ? bookmarks.isLoading ? 'tagMap.loading' : bookmarks.isError ? 'tagMap.error' : 'tagMap.noMatched'
                      : other.isLoading ? 'tagMap.loading' : other.isError ? 'tagMap.error' : 'tagMap.noMatches')}
                    onCompare={compare} onYear={selectYear} onPick={select}
                    onReveal={next => { chooseView(next); reveal(); }} />
                ) : <small>{t('tagMap.noMatches')}</small>}
            </>}
            {search && count > 0 && (
              <MapSelection
                atlas={atlas}
                query={query}
                page={first}
                chipsOnly={view === 'artists'}
                onChange={update}
                onPreview={setPreview}
                onReveal={reveal}
              />
            )}
            {point && (
              <div className={styles.selected}>
                <div>
                  <h2>
                    <i className={styles.dot} />
                    {point[0]}
                  </h2>
                  <small>{t('tagMap.frequency', { count: point[1] })}</small>
                </div>
                {!search && (
                  <button className={styles.primary} onClick={reveal}>
                    {t('tagMap.view')}
                    <ArrowDown size={14} />
                  </button>
                )}
              </div>
            )}
            {taste && (
              <TasteSummary
                key={artist ?? "saved"}
                taste={taste}
                atlas={atlas}
                selected={selected}
                query={query}
                onPick={select}
                onGroup={focusGroup}
                onPreview={setPreview}
              />
            )}
            {group && groupId !== undefined && (
              <>
                <div className={styles.topic}>
                  <button
                    onClick={() => {
                      setSiblings(!siblings);
                      if (mobile) setExpanded(true);
                    }}
                    aria-expanded={siblings}
                  >
                    <Layers size={15} />
                    <strong>{group.name || t('tagMap.unnamed', { id: groupId + 1 })}</strong>
                    <small>{group.members.length}</small>
                    {siblings ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
                  </button>
                  <p>{group.description || group.examples}</p>
                  {search && (
                    <button className={styles.groupChoice} aria-pressed={query.groups.includes(groupId)}
                      onClick={() => focusGroup(groupId)}>
                      {t(query.groups.includes(groupId) ? 'tagMap.removeGroup' : 'tagMap.addGroup')}
                    </button>
                  )}
                  {siblings && (
                    <div className={styles.members}>
                      {group.members.map((id) => (
                        <button key={id} aria-pressed={query.tags.includes(id)} onClick={() => select(id)}>
                          {points[id]![0]}
                        </button>
                      ))}
                    </div>
                  )}
                </div>
                {point && <section className={styles.related}>
                  <h3>
                    {t('tagMap.related')}
                    <small>{t('tagMap.shared')}</small>
                  </h3>
                  <div className={styles.chips}>
                    {links.map(([id, n]) => (
                      <button key={id} aria-pressed={query.tags.includes(id)} onClick={() => select(id)}>
                        {points[id]![0]}
                        <small>{n.toLocaleString()}</small>
                      </button>
                    ))}
                    {links.length === 0 && (
                      <small>
                        {t(works.isLoading ? 'tagMap.loading' : works.isError ? 'tagMap.error' : 'tagMap.noLinks')}
                      </small>
                    )}
                  </div>
                </section>}
                <section className={styles.nearby}>
                  <h3>
                    {t('tagMap.nearby')}
                    <small>{t('tagMap.cosine')}</small>
                  </h3>
                  {group.similar.map(([id, score]) => {
                    const other = groups[id];
                    return (
                      <button
                        key={id}
                        style={tint(id)}
                        title={other.description || other.examples}
                        onMouseEnter={() => setPreview(id)}
                        onMouseLeave={() => setPreview(-1)}
                        onFocus={() => setPreview(id)}
                        onBlur={() => setPreview(-1)}
                        onClick={() => focusGroup(id)}
                      >
                        <i className={styles.dot} />
                        <span>{other.name || t('tagMap.unnamed', { id: id + 1 })}</span>
                        <small>{score.toFixed(3)}</small>
                      </button>
                    );
                  })}
                </section>
              </>
            )}
          </aside>
          {(count > 0 || artist) && (
            <section ref={resultRef} className={styles.results} data-artist={!!artist}>
              {artist && <ArtistTabs view={view} onSelect={chooseView} />}
              <div {...artist && { id: 'artist-results', role: 'tabpanel', 'aria-labelledby': 'artist-tab-' + view }}>
                <header>
                  <h2>{artist ? <>
                    {artist}{year && ' · ' + year}
                    {view === 'artists'
                      ? author.data && <small>{t('artistMap.size', { n: author.data.suggestions.length })}</small>
                      : first && <small>{t('artistMap.works', { n: first.total })}</small>}
                  </> : !search && point ? t('tagMap.works', { name: point[0] }) :
                    first ? t('tagMap.resultCount', { n: first.total }) : t('tagMap.results')}</h2>
                  {!artistMode && allLanguagesToggle}
                  {artist && view !== 'artists' && (
                    <div className={styles.resultControls}>
                      {view === 'similar' && <select aria-label={t('tagMap.sort')} value={query.sort}
                        onChange={e => update({ sort: e.target.value as MapQuery['sort'] })}>
                        <option value="similar">{t('tagMap.bySimilarity')}</option>
                        <option value="personal">{t('tagMap.byTaste')}</option>
                        <option value="latest">{t('tagMap.byLatest')}</option>
                      </select>}
                      <label><input type="checkbox" checked={query.hideSaved}
                        onChange={e => update({ hideSaved: e.target.checked })} />{t('tagMap.hideSaved')}</label>
                    </div>
                  )}
                </header>
                {view === 'artists' ? author.isLoading ? <LoadingSpinner /> : author.isError ? (
                  <button className={styles.more} onClick={() => author.refetch()}>{t('tagMap.retry')}</button>
                ) : (
                  <SimilarArtists atlas={atlas} suggestions={author.data?.suggestions ?? []}
                    onArtist={showArtist} onCompare={compareFromResults} onWork={workDetails ? openWork : undefined} />
                ) : <>
                  {view === 'similar' ? (
                    <p className={styles.scoreGuide}>
                      {t('artistMap.worksGuide')}
                      {query.sort === 'personal' && first && ' ' + t(first.personalized ? 'artistMap.personalGuide' : 'tagMap.tasteFallback')}
                    </p>
                  ) : search && count > 0 && first && (
                    <p className={styles.scoreGuide}>{t(first.personalized ? 'tagMap.personalGuide' : 'tagMap.scoreGuide')}</p>
                  )}
                  {works.isLoading ? (
                    <LoadingSpinner />
                  ) : (
                    works.data && (
                      <SearchResultGrid
                        articles={Array.from(results.values(), item => item.article)}
                        renderAction={search || workDetails ? article => (
                          <>
                            {search && (count > 0 || view === 'similar') && <Evidence item={results.get(article.Id)!} atlas={atlas} count={count} />}
                            {workDetails && (
                              <button className={styles.compare} onClick={() => openWork(article.Id)}>
                                <ScanSearch size={15} /> {t('tagMap.compare')}
                              </button>
                            )}
                          </>
                        ) : undefined}
                      />
                    )
                  )}
                  {works.isError && <p>{t('tagMap.error')}</p>}
                  {(works.hasNextPage || works.isError) && (
                    <button
                      className={styles.more}
                      disabled={works.isFetching}
                      onClick={() => (works.isError && !works.data ? works.refetch() : works.fetchNextPage())}
                    >
                      {t(works.isError ? 'tagMap.retry' : works.isFetching ? 'tagMap.loading' : 'tagMap.more')}
                    </button>
                  )}
                </>}
              </div>
            </section>
          )}
        </div>
      </div>
      {workId && (
        <MapWorkDialog
          key={workId}
          id={workId}
          atlas={atlas}
          filter={filter}
          onWork={openWork}
          onPick={select}
          onArtist={showArtist}
          onBack={depth > 1 || (depth && state?.fromLink) ? () => navigate(-1) : undefined}
          onClose={closeWork}
        />
      )}
    </section>
  );
}
