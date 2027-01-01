import { ArrowDown, Layers, Tag, X } from 'lucide-react';
import { Link } from 'react-router';
import { useTranslation } from 'react-i18next';
import type { MapQuery, MapSearchPage, TagAtlas } from '@violet-web/shared';
import { toggleId } from './model';
import styles from './MapSelection.module.css';

interface Props {
  query: MapQuery;
  atlas: TagAtlas;
  page?: MapSearchPage;
  chipsOnly?: boolean;
  onChange: (patch: Partial<MapQuery>) => void;
  onReveal: () => void;
  onPreview: (group: number) => void;
}

export function MapSelection({ query, atlas, page, chipsOnly, onChange, onReveal, onPreview }: Props) {
  const { t } = useTranslation();
  const { groups, tags } = query;
  const count = groups.length + tags.length;
  function chip(id: number, kind: 'groups' | 'tags') {
    const isGroup = kind === 'groups';
    const g = isGroup ? id : atlas.points[id]![2];
    const group = atlas.groups[g];
    const name = isGroup ? group.short || group.name || t('tagMap.unnamed', { id: g + 1 }) : atlas.points[id]![0];
    const Icon = isGroup ? Layers : Tag;
    return (
      <button
        key={kind + id}
        data-kind={kind}
        aria-label={t('tagMap.removeCondition', { name })}
        onMouseEnter={() => onPreview(g)}
        onMouseLeave={() => onPreview(-1)}
        onFocus={() => onPreview(g)}
        onBlur={() => onPreview(-1)}
        onClick={() => onChange({ [kind]: toggleId(query[kind], id) })}
      >
        <Icon size={13} />{name}<X size={13} />
      </button>
    );
  }
  return (
    <section className={styles.selection} aria-label={t('tagMap.conditions')}>
      <div className={styles.title}>
        <strong>{t('tagMap.conditions')} · {count}</strong>
        <button onClick={() => onChange({ groups: [], tags: [] })}>{t('tagMap.clearAll')}</button>
      </div>
      <div className={styles.choices}>
        {groups.map(id => chip(id, 'groups'))}
        {tags.map(id => chip(id, 'tags'))}
      </div>
      {!chipsOnly && <>
        <div className={styles.controls}>
          <select aria-label={t('tagMap.match')} value={query.match}
            onChange={e => onChange({ match: e.target.value as MapQuery['match'] })}>
            <option value="any">{t('tagMap.matchAny')}</option>
            <option value="all">{t('tagMap.matchAll')}</option>
          </select>
          <select aria-label={t('tagMap.sort')} value={query.sort}
            onChange={e => onChange({ sort: e.target.value as MapQuery['sort'] })}>
            <option value="similar">{t('tagMap.bySimilarity')}</option>
            <option value="personal">{t('tagMap.byTaste')}</option>
            <option value="latest">{t('tagMap.byLatest')}</option>
          </select>
        </div>
        <div className={styles.bottom}>
          <label><input type="checkbox" checked={query.hideSaved}
            onChange={e => onChange({ hideSaved: e.target.checked })} />{t('tagMap.hideSaved')}</label>
          <button onClick={onReveal}>
            {page ? t('tagMap.showCount', { n: page.total }) : t('tagMap.view')}<ArrowDown size={14} />
          </button>
        </div>
        {query.sort === 'personal' && page && !page.personalized && <small>{t('tagMap.tasteFallback')}</small>}
        {page && !page.total && <small>{t('tagMap.noMatches')}</small>}
        {page && page.total > 0 && (
          <ol className={styles.preview}>
            {page.items.slice(0, 3).map(({ article }, i) => (
              <li key={article.Id}>
                <Link to={'/article/' + article.Id} title={article.Title}>
                  <b>{i + 1}</b><span>{article.Title}</span>
                </Link>
              </li>
            ))}
          </ol>
        )}
      </>}
    </section>
  );
}

export function Evidence({ item, atlas, count }: {
  item: MapSearchPage['items'][number]; atlas: TagAtlas; count: number;
}) {
  const { t } = useTranslation();
  return (
    <div className={styles.evidence}>
      <div>
        <strong>{t('tagMap.score')} {item.score.toFixed(3)}</strong>
        {count > 0 && <span>{t('tagMap.matched', { n: item.matched, total: count })}</span>}
      </div>
      <p>{item.evidence.map(id => atlas.points[id]![0]).join(' · ')}</p>
    </div>
  );
}
