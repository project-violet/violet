import { useTranslation } from 'react-i18next';
import { usePaginationKeyboard } from '../../hooks/usePaginationKeyboard';
import styles from './Pagination.module.css';

type Props = {
  page: number;
  onPage: (page: number) => void;
  disabled?: boolean;
  keyboard?: boolean;
} & ({ totalPages: number; hasMore?: never } | { hasMore: boolean; totalPages?: never });

export function Pagination({ page, totalPages, hasMore, onPage, disabled, keyboard = true }: Props) {
  const { t } = useTranslation();
  const count = totalPages ?? page + (hasMore ? 2 : 1);
  usePaginationKeyboard(page, count, onPage, keyboard && !disabled);
  if (count <= 1) return null;

  return (
    <nav className={styles.pagination} aria-label={t('settings.display.pagination')}>
      <button type="button" disabled={disabled || page <= 0} onClick={() => onPage(page - 1)}>
        {t('home.prev')}
      </button>
      <span aria-live="polite">{page + 1}{totalPages !== undefined && ' / ' + totalPages}</span>
      <button type="button" disabled={disabled || page >= count - 1} onClick={() => onPage(page + 1)}>
        {t('home.next')}
      </button>
    </nav>
  );
}
