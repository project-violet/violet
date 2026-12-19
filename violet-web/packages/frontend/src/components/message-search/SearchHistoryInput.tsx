import { useId, useState } from 'react';
import { useTranslation } from 'react-i18next';
import type { HistoryScope } from '../../api/message-search';
import { useMessageSearchHistory } from '../../hooks/useMessageSearchHistory';
import styles from '../../pages/MessageSearchPage.module.css';

interface Props {
  scope: HistoryScope;
  value: string;
  onChange: (value: string) => void;
  onSelect: (query: string) => void;
  placeholder: string;
  className?: string;
}

export function SearchHistoryInput({ scope, value, onChange, onSelect, placeholder, className }: Props) {
  const { t } = useTranslation();
  const historyId = useId();
  const { data } = useMessageSearchHistory(scope, value);
  const historyItems = data?.items ?? [];
  const [open, setOpen] = useState(false);
  const initial = scope === 'message' ? 0 : -1;
  const [index, setIndex] = useState(initial);
  const isHistoryOpen = open && historyItems.length > 0;
  const active = isHistoryOpen && index < historyItems.length ? index : -1;

  function select(query: string) {
    setOpen(false);
    onChange(query);
    onSelect(query);
  }

  return (
    <>
      <input
        className={className} type="text" autoComplete="off" value={value}
        placeholder={placeholder} aria-label={placeholder} role="combobox"
        aria-expanded={isHistoryOpen} aria-autocomplete="list"
        aria-controls={isHistoryOpen ? historyId : undefined}
        aria-activedescendant={active >= 0 ? historyId + '-' + active : undefined}
        onChange={e => { onChange(e.target.value); setOpen(true); setIndex(initial); }}
        onFocus={() => { setOpen(true); setIndex(initial); }}
        onClick={() => setOpen(true)}
        onBlur={() => setOpen(false)}
        onKeyDown={e => {
          if (e.nativeEvent.isComposing) return;
          if (e.key === 'Escape') setOpen(false);
          if (e.key === 'Enter' || (e.key === 'Tab' && !e.shiftKey)) {
            setOpen(false);
            if (active >= 0) {
              e.preventDefault();
              select(historyItems[active].query);
            }
          }
          if ((e.key === 'ArrowDown' || e.key === 'ArrowUp') && historyItems.length) {
            e.preventDefault();
            const n = historyItems.length;
            const next = e.key === 'ArrowDown' ? (active + 1) % n : (active < 0 ? n - 1 : (active + n - 1) % n);
            setOpen(true);
            setIndex(next);
            requestAnimationFrame(() => document.getElementById(historyId + '-' + next)?.scrollIntoView({ block: 'nearest' }));
          }
        }}
      />
      {isHistoryOpen && (
        <div
          id={historyId}
          className={styles.historyDropdown}
          role="listbox"
        >
          <div className={styles.historyHeader}>
            {t('messageSearch.searchHistory')}
          </div>
          {historyItems.map((item, index) => (
            <button
              key={item.query}
              id={`${historyId}-${index}`}
              type="button"
              className={`${styles.historyItem} ${
                index === active ? styles.highlighted : ''
              }`}
              onMouseDown={(event) => event.preventDefault()}
              onMouseEnter={() => setIndex(index)}
              tabIndex={-1}
              onClick={() => select(item.query)}
              role="option"
              aria-selected={index === active}
            >
              <span className={styles.historyQuery}>{item.query}</span>
              <span className={styles.historyCount}>
                {t('messageSearch.historyCount', { count: item.searchCount })}
              </span>
            </button>
          ))}
        </div>
      )}
    </>
  );
}
