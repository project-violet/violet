import { useEffect, useMemo, useRef, useState, type CSSProperties } from 'react';
import { useSearchParams } from 'react-router';
import { useTranslation } from 'react-i18next';
import {
  ArrowDown,
  Check,
  ChevronDown,
  ChevronUp,
  Layers,
  Map as MapIcon,
  Maximize2,
  Minimize2,
  RotateCw,
} from 'lucide-react';
import type { TagAtlas } from '@violet-web/shared';
import { useAppStore } from '../stores/app-store';
import { useIsMobile } from '../hooks/useMediaQuery';
import { useTagAtlas, useTagMapStatus, useTagWorks } from '../hooks/useTagMap';
import { LoadingSpinner } from '../components/common/LoadingSpinner';
import { SearchResultGrid } from '../components/search/SearchResultGrid';
import { TagCanvas } from '../components/tag-map/TagCanvas';
import { MapSearch } from '../components/tag-map/MapSearch';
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
  return <Explorer atlas={map.data} />;
}

function Explorer({ atlas }: { atlas: TagAtlas }) {
  const { t } = useTranslation();
  const [params, setParams] = useSearchParams();
  const mobile = useIsMobile();
  const { points, groups } = atlas;
  const { tags, total } = useMemo(() => {
    const tags = new Map<string, number>(atlas.aliases);
    let total = 0;
    atlas.points.forEach((p, i) => {
      if (p) {
        tags.set(p[0], i);
        total++;
      }
    });
    return { tags, total };
  }, [atlas]);
  const selected = tags.get(params.get('tag') || '') ?? atlas.initial;
  const [name, count, groupId] = points[selected]!;
  const group = groups[groupId];
  const language = useAppStore((s) => s.contentLanguage);
  const excluded = useAppStore((s) => s.excludedTags);
  const [allLanguages, setAllLanguages] = useState(false);
  const filter = { language: allLanguages ? 'all' : language, exclude: excluded };
  const works = useTagWorks(selected, filter);
  const links = works.data?.pages[0].links || [];
  const resultRef = useRef<HTMLElement>(null);
  const sheetRef = useRef<HTMLDivElement>(null);
  const [preview, setPreview] = useState(-1);
  const [expanded, setExpanded] = useState(false);
  const [wide, setWide] = useState(false);
  const [layers, setLayers] = useState({ outlines: true, names: true, lines: true });
  const [siblings, setSiblings] = useState(false);
  const dragY = useRef<number | null>(null);
  const suppressClick = useRef(false);
  const tint = (id: number) => ({ '--hue': groups[id].hue }) as CSSProperties;
  function select(id: number) {
    setPreview(-1);
    setExpanded(false);
    setSiblings(false);
    if (selected !== id) setParams({ tag: points[id]![0] });
  }
  function reveal() {
    if (mobile) setExpanded(true);
    if (wide) setWide(false);
    requestAnimationFrame(() => resultRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' }));
  }
  useEffect(() => {
    if (mobile && !expanded) sheetRef.current?.scrollTo(0, 0);
  }, [mobile, expanded, selected]);
  useEffect(() => {
    function escape(e: KeyboardEvent) {
      if (e.key === 'Escape') {
        setWide(false);
        setExpanded(false);
      }
    }
    window.addEventListener('keydown', escape);
    return () => window.removeEventListener('keydown', escape);
  }, []);
  return (
    <section className={styles.page} data-wide={wide} aria-label={t('nav.tagMap')}>
      <div className={styles.toolbar}>
        <div className={styles.heading}>
          <MapIcon size={23} />
          <h1>{t('nav.tagMap')}</h1>
          <small>{t('tagMap.stats', { tags: total, groups: groups.length })}</small>
        </div>
        <MapSearch atlas={atlas} filter={filter} onPick={select} />
        <button
          className={styles.icon}
          aria-label={t(wide ? 'tagMap.shrink' : 'tagMap.expand')}
          title={t(wide ? 'tagMap.shrink' : 'tagMap.expand')}
          onClick={() => setWide(!wide)}
        >
          {wide ? <Minimize2 size={18} /> : <Maximize2 size={18} />}
        </button>
      </div>
      <div className={styles.layout} data-expanded={expanded}>
        <div className={styles.stage}>
          <TagCanvas
            atlas={atlas}
            active={selected}
            preview={preview}
            related={links.map(([i]) => i)}
            onPick={select}
            {...layers}
          />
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
          <aside className={styles.panel} style={tint(groupId)}>
            <div className={styles.selected}>
              <div>
                <h2>
                  <i className={styles.dot} />
                  {name}
                </h2>
                <small>{t('tagMap.frequency', { count })}</small>
              </div>
              <button className={styles.primary} onClick={reveal}>
                {t('tagMap.view')}
                <ArrowDown size={14} />
              </button>
            </div>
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
              {siblings && (
                <div className={styles.members}>
                  {group.members.map((id) => (
                    <button key={id} aria-pressed={id === selected} onClick={() => select(id)}>
                      {points[id]![0]}
                    </button>
                  ))}
                </div>
              )}
            </div>
            <section className={styles.related}>
              <h3>
                {t('tagMap.related')}
                <small>{t('tagMap.shared')}</small>
              </h3>
              <div className={styles.chips}>
                {links.map(([id, n]) => (
                  <button key={id} onClick={() => select(id)}>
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
            </section>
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
                    onClick={() => select(other.members[0])}
                  >
                    <i className={styles.dot} />
                    <span>{other.name || t('tagMap.unnamed', { id: id + 1 })}</span>
                    <small>{score.toFixed(3)}</small>
                  </button>
                );
              })}
            </section>
          </aside>
          <section ref={resultRef} className={styles.results}>
            <header>
              <h2>{t('tagMap.works', { name })}</h2>
              {language !== 'all' && (
                <label>
                  <input
                    type="checkbox"
                    checked={allLanguages}
                    onChange={(e) => setAllLanguages(e.target.checked)}
                  />
                  {t('tagMap.all')}
                </label>
              )}
            </header>
            {works.isLoading ? (
              <LoadingSpinner />
            ) : (
              works.data && <SearchResultGrid articles={works.data.pages.flatMap((p) => p.articles)} />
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
          </section>
        </div>
      </div>
    </section>
  );
}
