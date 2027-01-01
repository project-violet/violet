import { useEffect, useRef, useState } from 'react';
import { Link } from 'react-router';
import { ArrowDown, ArrowLeftRight, ArrowUpRight, BookOpen, ScanSearch, Users } from 'lucide-react';
import type { ArtistResult, ArtistView, MapTitle, TagAtlas } from '@violet-web/shared';
import { useTranslation } from 'react-i18next';
import { WorkThumbnail } from '../common/WorkThumbnail';
import styles from './ArtistResults.module.css';

const views = [
  ['works', 'artistMap.ownWorks', BookOpen],
  ['similar', 'tagMap.similarWorks', ScanSearch],
  ['artists', 'artistMap.similar', Users],
] as const;

// The compact buttons in the map panel jump to the corresponding results below.
export function ArtistTabs({ view, onSelect, compact = false }: {
  view: ArtistView;
  onSelect: (view: ArtistView) => void;
  compact?: boolean;
}) {
  const { t } = useTranslation();
  return (
    <div className={compact ? styles.shortcuts : styles.tabs} role={compact ? 'group' : 'tablist'}
      aria-label={t('artistMap.mode')}>
      {views.map(([key, label, Icon], i) => (
        <button key={key}
          {...compact ? { 'aria-pressed': key === view } : {
            role: 'tab',
            id: 'artist-tab-' + key,
            'aria-selected': key === view,
            'aria-controls': 'artist-results',
            tabIndex: key === view ? 0 : -1,
          }}
          onClick={() => onSelect(key)}
          onKeyDown={e => {
            if (compact) return;
            const index = e.key === 'ArrowRight' ? (i + 1) % views.length
              : e.key === 'ArrowLeft' ? (i + views.length - 1) % views.length
              : e.key === 'Home' ? 0 : e.key === 'End' ? views.length - 1 : -1;
            if (index < 0) return;
            e.preventDefault();
            const next = views[index][0];
            document.getElementById('artist-tab-' + next)?.focus({ preventScroll: true });
            onSelect(next);
          }}>
          {!compact && <Icon size={16} />}
          {t(label)}
          {compact && <ArrowDown size={12} />}
        </button>
      ))}
    </div>
  );
}

function ArtistPreviews({ works, onWork }: { works: MapTitle[]; onWork?: (id: number) => void }) {
  const row = useRef<HTMLDivElement>(null);
  const [visible, setVisible] = useState<Set<number>>(() => new Set());
  useEffect(() => {
    if (!row.current) return;
    // Only resolve covers visible at the current width and near the viewport.
    const observer = new IntersectionObserver(entries => {
      const hits = entries.filter(entry => entry.isIntersecting);
      if (!hits.length) return;
      for (const { target } of hits) observer.unobserve(target);
      setVisible(previous => {
        const next = new Set(previous);
        for (const { target } of hits) next.add(Number(target.getAttribute('data-work')));
        return next;
      });
    }, { rootMargin: '180px 0px' });
    for (const cover of row.current.children) observer.observe(cover);
    return () => observer.disconnect();
  }, [works]);
  return (
    <div ref={row} className={styles.previews}>
      {works.map(({ Id, Title }) => {
        const label = Title?.trim() || '#' + Id;
        const preview = (
          <>
            <span className={styles.cover}>
              {visible.has(Id) && <WorkThumbnail articleId={Id} size="fluid" />}
            </span>
            <span className={styles.title} dir="auto">{label}</span>
          </>
        );
        return onWork ? (
          <button key={Id} data-work={Id} title={label} aria-haspopup="dialog" onClick={() => onWork(Id)}>
            {preview}
          </button>
        ) : (
          <Link key={Id} data-work={Id} title={label} to={'/article/' + Id}>{preview}</Link>
        );
      })}
    </div>
  );
}

export function SimilarArtists({ atlas, suggestions, onArtist, onCompare, onWork }: {
  atlas: TagAtlas;
  suggestions: ArtistResult['suggestions'];
  onArtist: (name: string) => void;
  onCompare: (name: string) => void;
  onWork?: (id: number) => void;
}) {
  const { t } = useTranslation();
  return (
    <>
      <p className={styles.guide}>{t('artistMap.artistGuide')} {t('artistMap.scoreGuide')}</p>
      {!suggestions.length && <p>{t('tagMap.empty')}</p>}
      <ol className={styles.cards}>
        {suggestions.map(({ name, similarity, count, shared, previews }, i) => (
          <li key={name}>
            <div className={styles.identity}>
              <button className={styles.name} onClick={() => onArtist(name)} title={t('artistMap.open')}>
                <b>{i + 1}</b><strong>{name}</strong><ArrowUpRight size={16} />
              </button>
              <div className={styles.meta}>
                <span>{t('artistMap.analysed', { n: count })}</span>
                <strong>{t('tagMap.similarity')} {similarity.toFixed(3)}</strong>
              </div>
            </div>
            {!!shared?.length && (
              <div className={styles.common} aria-label={t('artistMap.common')}>
                {shared.map(tag => <span key={tag}>{atlas.points[tag]![0]}</span>)}
              </div>
            )}
            <div className={styles.actions}>
              <button onClick={() => onArtist(name)}>{t('artistMap.open')}<ArrowUpRight size={14} /></button>
              <button onClick={() => onCompare(name)}><ArrowLeftRight size={14} />{t('artistMap.compare')}</button>
            </div>
            {!!previews?.length && <ArtistPreviews works={previews} onWork={onWork} />}
          </li>
        ))}
      </ol>
    </>
  );
}
