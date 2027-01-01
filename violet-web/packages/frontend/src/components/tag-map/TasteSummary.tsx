import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { ChevronDown, ChevronUp } from 'lucide-react';
import type { MapQuery, TagAtlas } from '@violet-web/shared';
import type { Taste } from './taste';
import styles from '../../pages/TagMapPage.module.css';

const pageSize = 12;

export function TasteSummary({ taste, atlas, selected, query, onPick, onGroup, onPreview }: {
  taste: Taste;
  atlas: TagAtlas;
  selected: number | undefined;
  query: MapQuery;
  onPick: (id: number) => void;
  onGroup: (id: number) => void;
  onPreview: (group: number) => void;
}) {
  const { t } = useTranslation();
  const [limit, setLimit] = useState(pageSize);
  const [groupsOpen, setGroupsOpen] = useState(true);
  const more = Math.min(pageSize, taste.priority.length - limit);
  const preview = (id: number) => ({
    onMouseEnter: () => onPreview(id),
    onMouseLeave: () => onPreview(-1),
    onFocus: () => onPreview(id),
    onBlur: () => onPreview(-1),
  });
  return (
    <section className={styles.tasteSummary} aria-label={t(taste.artist ? 'artistMap.mode' : 'tagMap.taste')}>
      {selected !== undefined && <TagStats taste={taste} atlas={atlas} selected={selected} />}
      {!taste.artist && <small>{t('tagMap.tasteStats', { n: taste.matched, total: taste.total, tags: taste.priority.length })}</small>}
      {taste.highlights.length > 0 && (
        <>
          <button
            className={styles.groupToggle}
            aria-expanded={groupsOpen}
            onClick={() => setGroupsOpen(!groupsOpen)}
          >
            {t(taste.artist ? 'artistMap.groups' : 'tagMap.tasteGroups')}
            {groupsOpen ? <ChevronUp size={15} /> : <ChevronDown size={15} />}
          </button>
          {groupsOpen && (
            <div className={styles.tasteGrid + ' ' + styles.rankGrid} role="group" aria-label={t(taste.artist ? 'artistMap.groups' : 'tagMap.tasteGroups')}>
              {taste.highlights.map(({ id, name }) => (
                <button
                  key={id}
                  aria-pressed={query.groups.includes(id)}
                  {...preview(id)}
                  title={atlas.groups[id].name || name}
                  onClick={() => onGroup(id)}
                >
                  <b>{taste.ranks[id]}</b>
                  <span>{name}</span>
                  <small>{taste.groups[id].toFixed(2)}×</small>
                </button>
              ))}
            </div>
          )}
        </>
      )}
      <strong className={styles.highlights}>{t(taste.artist ? 'artistMap.tags' : 'tagMap.tasteHighlights')}</strong>
      <div className={styles.tasteGrid} data-artist={taste.artist}>
        {taste.priority.slice(0, limit).map((id) => {
          const [name, , group] = atlas.points[id]!;
          const { band, lift, n } = taste.tags[id];
          return (
            <button
              key={id}
              aria-pressed={query.tags.includes(id)}
              title={t(taste.artist ? 'artistMap.works' : 'tagMap.savedCount', { n })}
              {...preview(group)}
              onClick={() => onPick(id)}
            >
              <span>{name}</span>
              {taste.artist && <small>{Math.round(100 * n / taste.matched)}%</small>}
              <small style={{ color: 'var(--taste-' + band + ')' }}>{lift.toFixed(2)}×</small>
            </button>
          );
        })}
      </div>
      {taste.priority.length > pageSize && (
        <div className={styles.tasteActions}>
          {more > 0 && (
            <button onClick={() => setLimit(limit + more)}>{t('tagMap.moreTags', { n: more })}</button>
          )}
          {limit > pageSize && <button onClick={() => setLimit(pageSize)}>{t('tagMap.less')}</button>}
        </div>
      )}
      <small className={styles.tasteGuide}>{t(taste.artist ? 'artistMap.guide' : 'tagMap.tasteGuide')}</small>
      {taste.highlights.length > 0 && <small className={styles.rankGuide}>{t('tagMap.tasteRanks')}</small>}
    </section>
  );
}

function TagStats({ taste, atlas, selected }: { taste: Taste; atlas: TagAtlas; selected: number }) {
  const { t, i18n } = useTranslation();
  const { n, lift, band } = taste.tags[selected];
  const share = n / taste.matched;
  const baseline = atlas.points[selected]![1] / taste.population;
  const percent = new Intl.NumberFormat(i18n.language, { style: 'percent', maximumSignificantDigits: 3 });
  return (
    <>
      <div className={styles.tasteTitle}>
        <strong>{t(taste.artist ? 'artistMap.works' : 'tagMap.savedCount', { n })}</strong>
        <b style={{ color: 'var(--taste-' + band + ')' }}>{t('tagMap.lift')} {lift.toFixed(2)}×</b>
      </div>
      {[share, baseline].map((value, i) => (
        <div className={styles.share} key={i}>
          <span>{t(i ? 'tagMap.corpus' : taste.artist ? 'artistMap.artist' : 'tagMap.saved')}</span>
          <span><i style={{ width: (100 * value / Math.max(share, baseline)) + '%' }} /></span>
          <span>{percent.format(value)}</span>
        </div>
      ))}
    </>
  );
}
