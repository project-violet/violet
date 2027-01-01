import { useId, useMemo, useRef, useState } from 'react';
import { ArrowLeftRight, Bookmark, ChevronDown, Search, X } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import type { ArtistEntry, ArtistResult, ArtistView, TagAtlas } from '@violet-web/shared';
import { ArtistTabs } from './ArtistResults';
import { artistMatches, type compareProfiles } from './artists';
import styles from './ArtistPanel.module.css';

interface PickerProps {
  directory: ArtistEntry[];
  label: string;
  except?: string;
  onArtist: (name: string) => void;
}

export function ArtistPicker({ directory, label, except, onArtist }: PickerProps) {
  const { t } = useTranslation();
  const list = useId();
  const input = useRef<HTMLInputElement>(null);
  const [value, setValue] = useState('');
  const [open, setOpen] = useState(false);
  const [cursor, setCursor] = useState(0);
  const hits = useMemo(() => artistMatches(directory, value, except), [directory, value, except]);
  function choose(name: string) {
    setOpen(false);
    setValue('');
    setCursor(0);
    input.current?.blur();
    onArtist(name);
  }
  return (
    <div className={styles.picker} onBlur={e => {
      if (!e.currentTarget.contains(e.relatedTarget)) setOpen(false);
    }}>
      <Search size={16} />
      <input ref={input} value={value} placeholder={label} aria-label={label} autoComplete="off"
        role="combobox" aria-expanded={open} aria-controls={list} maxLength={256}
        aria-activedescendant={open && hits[cursor] ? list + '-' + cursor : undefined}
        onChange={e => { setValue(e.target.value); setOpen(true); setCursor(0); }}
        onFocus={() => setOpen(true)}
        onKeyDown={e => {
          if (e.nativeEvent.isComposing) return;
          if (e.key === 'Escape') { e.stopPropagation(); input.current?.blur(); }
          if (e.key === 'Enter' && hits[cursor]) choose(hits[cursor].name);
          if (hits.length && ['ArrowUp', 'ArrowDown'].includes(e.key)) {
            e.preventDefault();
            const i = (cursor + (e.key === 'ArrowDown' ? 1 : -1) + hits.length) % hits.length;
            setCursor(i);
            document.getElementById(list + '-' + i)?.scrollIntoView({ block: 'nearest' });
          }
        }} />
      {value && <button aria-label={t('tagMap.clear')} onMouseDown={e => e.preventDefault()}
        onClick={() => { setValue(''); setCursor(0); input.current?.focus(); }}><X size={15} /></button>}
      {open && <div id={list} role="listbox" className={styles.hits}>
        {hits.map(({ name, count }, i) => <button key={name} id={list + '-' + i}
          role="option" aria-selected={i === cursor} onMouseDown={e => e.preventDefault()}
          onClick={() => choose(name)}>
          <span>{name}</span><small>{t('artistMap.works', { n: count })}</small>
        </button>)}
        {!hits.length && <p>{t('tagMap.empty')}</p>}
      </div>}
    </div>
  );
}

type Entry = ArtistEntry & { similarity?: number };

function ArtistList({ items, onArtist }: { items: Entry[]; onArtist: PickerProps['onArtist'] }) {
  const { t } = useTranslation();
  return <div className={styles.list}>
    {items.map(({ name, count, similarity }) => (
      <button key={name} onClick={() => onArtist(name)}>
        <span>{name}</span>
        <small>{t('artistMap.works', { n: count })}</small>
        {similarity !== undefined && <b>{similarity.toFixed(2)}</b>}
      </button>
    ))}
  </div>;
}

export function ArtistBrowse({ data, onArtist }: { data: ArtistResult; onArtist: PickerProps['onArtist'] }) {
  const { t } = useTranslation();
  return <div className={styles.browse}>
    {!!data.suggestions.length && <>
      <h3>{t('artistMap.discover')}</h3>
      <small>{t('artistMap.discoveryGuide')}</small>
      <ArtistList items={data.suggestions} onArtist={onArtist} />
    </>}
    <h3>{t('artistMap.popular')}</h3>
    <ArtistList items={data.directory?.slice(0, 12) ?? []} onArtist={onArtist} />
    {!data.directory?.length && <small>{t('tagMap.noMatches')}</small>}
  </div>;
}

interface ProfileProps {
  atlas: TagAtlas;
  directory: ArtistEntry[];
  profile: NonNullable<ArtistResult['profile']>;
  view: ArtistView;
  year?: number;
  comparison?: ReturnType<typeof compareProfiles>;
  versus?: string;
  comparingTaste: boolean;
  compareMessage?: string;
  onCompare: (name?: string, taste?: boolean) => void;
  onYear: (year?: number) => void;
  onReveal: (view: ArtistView) => void;
  onPick: (tag: number) => void;
}

export function ArtistProfile({ atlas, directory, profile, view, year, comparison, versus, comparingTaste,
  compareMessage, onCompare, onYear, onReveal, onPick }: ProfileProps) {
  const { t } = useTranslation();
  const [gaps, setGaps] = useState(false);
  const compare = comparingTaste || !!versus;
  const [choosing, setChoosing] = useState(false);
  return <section className={styles.profile}>
    <h2>{profile.name}</h2>
    <div className={styles.stats}>
      <span>{t('artistMap.analysed', { n: profile.matched })}</span>
      {profile.affinity !== null && <span title={t('artistMap.scoreGuide')}>
        {t('artistMap.affinity')} <b>{profile.affinity.toFixed(2)}</b>
      </span>}
    </div>
    <ArtistTabs view={view} onSelect={onReveal} compact />
    {profile.matched < 5 && <small>{t('artistMap.small')}</small>}
    <div className={styles.actions}>
      <button aria-pressed={comparingTaste} onClick={() => { setChoosing(false); onCompare(undefined, !comparingTaste); }}>
        <Bookmark size={13} />{t('artistMap.myCompare')}
      </button>
      <button aria-pressed={!!versus || choosing} onClick={() => setChoosing(!choosing)}>
        <ArrowLeftRight size={13} />{t('artistMap.compare')}
      </button>
    </div>
    {choosing && <ArtistPicker directory={directory} label={t('artistMap.other')} except={profile.name}
      onArtist={name => { setChoosing(false); onCompare(name); }} />}
    {compare && <div className={styles.compare}>
      <button className={styles.close} onClick={() => onCompare()} aria-label={t('artistMap.clearCompare')}>
        <span>{profile.name} × {comparingTaste ? t('tagMap.taste') : versus}</span><X size={14} />
      </button>
      {comparison ? <>
        <div className={styles.actions}>
          <button aria-pressed={!gaps} onClick={() => setGaps(false)}>{t('artistMap.common')}</button>
          <button aria-pressed={gaps} onClick={() => setGaps(true)}>{t('artistMap.gaps')}</button>
        </div>
        <small>{t('artistMap.overlapGuide')}</small>
        {(gaps ? comparison.gaps : comparison.common).map(id => (
          <button key={id} className={styles.values} onClick={() => onPick(id)}>
            <span>{atlas.points[id]![0]}</span>
            {[comparison.a, comparison.b].map(({ tags, matched }, i) => (
              <b key={i}>{(100 * tags[id].n / matched).toFixed(1)}%</b>
            ))}
          </button>
        ))}
        {!(gaps ? comparison.gaps : comparison.common).length && <small>{t('tagMap.empty')}</small>}
      </> : <small>{compareMessage}</small>}
    </div>}
    {(profile.years.length > 1 || year) && <details>
      <summary>{t('artistMap.timeline')}{year && ' · ' + year}<ChevronDown size={14} /></summary>
      <small>{t('artistMap.timelineGuide')}</small>
      <button className={styles.year} aria-pressed={!year} onClick={() => onYear()}>{t('artistMap.allYears')}</button>
      {profile.years.map(row => <button key={row.year} className={styles.year}
        aria-pressed={year === row.year} onClick={() => onYear(row.year === year ? undefined : row.year)}>
        <b>{row.year}</b>
        <span>{row.tags.map(id => atlas.points[id]![0]).join(' · ')}</span>
        <small>{t('artistMap.works', { n: row.count })}</small>
      </button>)}
    </details>}
    {year && <button className={styles.year} aria-pressed onClick={() => onYear()}>{year}<X size={13} /></button>}
  </section>;
}
