import { useEffect, useRef, useState } from 'react';
import { Link } from 'react-router';
import { useTranslation } from 'react-i18next';
import { ArrowLeft, ArrowUpRight, ChevronRight, PenTool, ScanSearch, X } from 'lucide-react';
import type { MapWork, TagAtlas } from '@violet-web/shared';
import type { MapFilter } from '../../api/tag-map';
import { useMapWork } from '../../hooks/useTagMap';
import { LoadingSpinner } from '../common/LoadingSpinner';
import { WorkThumbnail } from '../common/WorkThumbnail';
import styles from './MapWorkDialog.module.css';

interface DialogProps {
  id: number;
  filter: MapFilter;
  atlas: TagAtlas;
  onPick: (id: number) => void;
  onWork: (id: number) => void;
  onArtist: (name: string) => void;
  onBack?: () => void;
  onClose: () => void;
}

function Tags({ items, limit, atlas, onPick }: Pick<DialogProps, 'atlas' | 'onPick'> & {
  items: { id: number; hits?: number }[];
  limit: number;
}) {
  const { t } = useTranslation();
  const [expanded, setExpanded] = useState(false);
  const [query, setQuery] = useState('');
  const searchable = items.length > 30;
  const visible = expanded
    ? items.filter(({ id }) => atlas.points[id]?.[0].toLowerCase().includes(query.trim().toLowerCase()))
    : items.slice(0, limit);
  return (
    <>
      {expanded && searchable && (
        <input
          type="search"
          aria-label={t('tagMap.filterTags')}
          placeholder={t('tagMap.filterTags')}
          value={query}
          onChange={(event) => setQuery(event.target.value)}
        />
      )}
      <div className={styles.tags} data-expanded={expanded}>
        {visible.map(({ id, hits }) => {
          const point = atlas.points[id];
          return point && (
            <button key={id} onClick={() => onPick(id)}>
              {point[0]}
              {hits !== undefined && <small>{hits.toLocaleString()}</small>}
            </button>
          );
        })}
        {!visible.length && <small>{t('tagMap.empty')}</small>}
      </div>
      {items.length > limit && (
        <button className={styles.toggle} aria-expanded={expanded} onClick={() => {
          setQuery('');
          setExpanded(!expanded);
        }}>
          {expanded ? t('tagMap.less') : t('tagMap.moreTags', { n: items.length - limit })}
        </button>
      )}
    </>
  );
}

function Comparison({ work, atlas, onPick, onWork, onArtist }: Pick<DialogProps, 'atlas' | 'onPick' | 'onWork' | 'onArtist'> & {
  work: MapWork;
}) {
  const { t } = useTranslation();
  return (
    <>
      <div className={styles.source}>
        <Link to={'/article/' + work.Id} className={styles.identity}>
          <WorkThumbnail articleId={work.Id} />
          <div>
            <small>#{work.Id}</small>
            <h2>{work.Title} <ArrowUpRight size={15} /></h2>
          </div>
        </Link>
        {!!work.artists?.length && (
          <div className={styles.bylines}>
            {work.artists.map(name => (
              <button key={name} onClick={() => onArtist(name)}>
                <PenTool size={13} />{name} · {t('artistMap.open')}
              </button>
            ))}
          </div>
        )}
        <h3>{t('tagMap.ocrTags', { n: work.tags.length })}<small>{t('tagMap.hits')}</small></h3>
        <Tags items={work.tags} limit={10} atlas={atlas} onPick={onPick} />
      </div>
      <div className={styles.results}>
        <h3>{t('tagMap.similarWorks')} <span>{work.neighbors.length}</span></h3>
        <p>{t('tagMap.method')}</p>
        {work.neighbors.length < 10 && <p>{t('tagMap.filtered')}</p>}
        <ol>
          {work.neighbors.map((item) => (
            <li key={item.Id} value={item.rank}>
              <div className={styles.cover}>
                <Link to={'/article/' + item.Id} aria-label={t('tagMap.work') + ' #' + item.Id}>
                  <WorkThumbnail articleId={item.Id} />
                </Link>
                <span>{item.rank}</span>
              </div>
              <div className={styles.match}>
                <div className={styles.meta}>
                  <small>#{item.Id}</small>
                  <strong>{t('tagMap.similarity')} {item.score.toFixed(3)}</strong>
                </div>
                <button className={styles.next} onClick={() => onWork(item.Id)}>
                  <span>{item.Title}</span><ChevronRight size={17} />
                </button>
                <small>{t('tagMap.commonTags', { n: item.shared.length })}</small>
                {item.shared.length > 0 && (
                  <Tags items={item.shared.map((id) => ({ id }))} limit={4} atlas={atlas} onPick={onPick} />
                )}
              </div>
            </li>
          ))}
        </ol>
      </div>
    </>
  );
}

export function MapWorkDialog({ id, filter, onBack, onClose, ...actions }: DialogProps) {
  const { t } = useTranslation();
  const ref = useRef<HTMLDialogElement>(null);
  const work = useMapWork(id, filter);
  useEffect(() => {
    const dialog = ref.current!;
    dialog.showModal();
    return () => dialog.close();
  }, []);
  return (
    <dialog
      ref={ref}
      className={styles.dialog}
      aria-labelledby="map-work-title"
      onCancel={(event) => { event.preventDefault(); onClose(); }}
      onClick={(event) => { if (event.target === event.currentTarget) onClose(); }}
    >
      <header>
        {onBack ? (
          <button onClick={onBack} aria-label={t('viewer.back')}><ArrowLeft size={19} /></button>
        ) : <ScanSearch size={20} />}
        <h2 id="map-work-title">{t('tagMap.compare')}</h2>
        <button onClick={onClose} aria-label={t('tagMap.close')}><X size={20} /></button>
      </header>
      <div className={styles.body}>
        {work.isLoading ? <LoadingSpinner /> : work.data ? (
          <Comparison work={work.data} {...actions} />
        ) : (
          <div className={styles.empty}>
            <p>{t(work.isError ? 'tagMap.error' : 'tagMap.workMissing')}</p>
            {work.isError && <button onClick={() => work.refetch()}>{t('tagMap.retry')}</button>}
          </div>
        )}
      </div>
    </dialog>
  );
}
