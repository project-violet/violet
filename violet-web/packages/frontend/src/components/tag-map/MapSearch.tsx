import { useEffect, useMemo, useRef, useState } from 'react';
import { useNavigate } from 'react-router';
import { useTranslation } from 'react-i18next';
import { BookOpen, Layers, Search, Tag, X } from 'lucide-react';
import type { TagAtlas } from '@violet-web/shared';
import type { MapFilter } from '../../api/tag-map';
import { useMapTitles } from '../../hooks/useTagMap';
import { makeIndex } from './model';
import styles from '../../pages/TagMapPage.module.css';

export function MapSearch({
  atlas,
  filter,
  onPick,
  onGroup,
  onWork,
}: {
  atlas: TagAtlas;
  filter: MapFilter;
  onPick: (id: number) => void;
  onGroup: (id: number) => void;
  onWork?: (id: number) => void;
}) {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const input = useRef<HTMLInputElement>(null);
  const [value, setValue] = useState('');
  const [search, setSearch] = useState('');
  const [open, setOpen] = useState(false);
  const [cursor, setCursor] = useState(0);
  const index = useMemo(() => makeIndex(atlas), [atlas]);
  const q = value.trim();
  useEffect(() => {
    const timer = setTimeout(() => setSearch(q), 250);
    return () => clearTimeout(timer);
  }, [q]);
  const titles = useMapTitles(open && q === search ? q : '', filter);
  const hits = [
    ...index(q),
    ...(titles.data || []).map((a) => ({ id: a.Id, label: a.Title, kind: 'work' as const })),
  ];
  useEffect(() => {
    if (open) document.getElementById('map-hit-' + cursor)?.scrollIntoView({ block: 'nearest' });
  }, [open, cursor]);
  function select(i: number) {
    const hit = hits[i];
    if (!hit) return;
    setOpen(false);
    setValue('');
    setCursor(0);
    input.current?.blur();
    if (hit.kind === 'work' && onWork) onWork(hit.id);
    else if (hit.kind === 'work') navigate('/article/' + hit.id);
    else if (hit.kind === 'group') onGroup(atlas.points[hit.id]![2]);
    else onPick(hit.id);
  }
  return (
    <div
      className={styles.search}
      onBlur={(e) => {
        if (!e.currentTarget.contains(e.relatedTarget)) setOpen(false);
      }}
    >
      <Search size={18} />
      <input
        ref={input}
        value={value}
        maxLength={100}
        type="text"
        role="combobox"
        aria-label={t('tagMap.search')}
        placeholder={t('tagMap.search')}
        autoComplete="off"
        aria-expanded={open && !!q}
        aria-controls="tag-map-hits"
        aria-activedescendant={open && hits[cursor] ? 'map-hit-' + cursor : undefined}
        onFocus={() => setOpen(true)}
        onChange={(e) => {
          setCursor(0);
          setOpen(true);
          setValue(e.target.value);
        }}
        onKeyDown={(e) => {
          if (e.nativeEvent.isComposing) return;
          if (e.key === 'Escape') {
            setOpen(false);
            input.current?.blur();
          }
          if (e.key === 'Enter' && open) select(cursor);
          if (hits.length && ['ArrowDown', 'ArrowUp'].includes(e.key)) {
            e.preventDefault();
            setCursor((cursor + (e.key === 'ArrowDown' ? 1 : -1) + hits.length) % hits.length);
          }
        }}
      />
      {value && (
        <button
          aria-label={t('tagMap.clear')}
          onClick={() => {
            setValue('');
            input.current?.focus();
          }}
        >
          <X size={16} />
        </button>
      )}
      {open && q && (
        <div role="listbox" id="tag-map-hits" className={styles.hits}>
          {hits.map((hit, i) => {
            const Icon = hit.kind === 'tag' ? Tag : hit.kind === 'group' ? Layers : BookOpen;
            return (
              <button
                key={hit.kind + hit.id}
                id={'map-hit-' + i}
                role="option"
                aria-selected={cursor === i}
                onMouseDown={(e) => e.preventDefault()}
                onClick={() => select(i)}
              >
                <Icon size={15} />
                <span>{hit.label}</span>
                <small>{hit.kind === 'work' ? '#' + hit.id : t('tagMap.' + hit.kind)}</small>
              </button>
            );
          })}
          {!hits.length && (
            <p>
              {q.length > 1 && (search !== q || titles.isFetching) ? t('tagMap.loading') : t('tagMap.empty')}
            </p>
          )}
        </div>
      )}
    </div>
  );
}
