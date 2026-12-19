import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { type HistoryScope, fetchMessageSearchHistory, recordMessageSearchHistory } from '../api/message-search';

export function useMessageSearchHistory(scope: HistoryScope, query: string, limit?: number) {
  return useQuery({
    queryKey: ['messageSearchHistory', scope, query, limit ?? 'all'],
    queryFn: () => fetchMessageSearchHistory(scope, query, limit),
    staleTime: 30 * 1000,
  });
}

export function useRecordMessageSearchHistory(scope: HistoryScope) {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: (query: string) => recordMessageSearchHistory(scope, query),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['messageSearchHistory', scope] });
    },
  });
}
