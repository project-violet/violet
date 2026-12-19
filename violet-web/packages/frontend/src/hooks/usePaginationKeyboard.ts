import { useEffect } from 'react';

/**
 * Adds Left/Right arrow key navigation for pagination.
 * Skips when focus is on an input/textarea or when scrollMode is not 'pagination'.
 */
export function usePaginationKeyboard(
  page: number,
  totalPages: number,
  setPage: (page: number) => void,
  enabled: boolean,
) {
  useEffect(() => {
    if (!enabled || totalPages <= 1) return;

    const handleKeyDown = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement;
      if (e.defaultPrevented || e.isComposing || e.altKey || e.metaKey || e.ctrlKey || e.shiftKey
        || target.isContentEditable || target.closest('input, textarea, select, [role="slider"], [role="dialog"]')
        || document.querySelector('dialog[open], [aria-modal="true"]')) return;

      if (e.key === 'ArrowLeft' && page > 0) {
        e.preventDefault();
        setPage(page - 1);
      } else if (e.key === 'ArrowRight' && page < totalPages - 1) {
        e.preventDefault();
        setPage(page + 1);
      }
    };

    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [page, totalPages, setPage, enabled]);
}
