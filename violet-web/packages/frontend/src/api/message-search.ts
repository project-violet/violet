import type {
  MessageSearchHistoryResponse,
  MessageSearchFilters,
  MessageSearchMode,
  MessageSearchResponse,
  MessageSearchStatusResponse,
  RecommendationRequest,
  RecommendationResponse,
} from '@violet-web/shared';
import { api } from './client';

export async function recommendWorks(input: RecommendationRequest, baseUrl: string, signal: AbortSignal) {
  const { data } = await api.post<RecommendationResponse>('/message-search/recommend',
    { ...input, baseUrl }, { signal, timeout: 130_000 });
  return data;
}

export async function messageSearch(
  query: string,
  mode: MessageSearchMode,
  limit = 100,
  baseUrl?: string,
  articleId?: string,
  filters: MessageSearchFilters = {},
): Promise<MessageSearchResponse> {
  const { data } = await api.get<MessageSearchResponse>('/message-search', {
    params: { q: query, mode, limit, baseUrl, articleId, ...filters },
    timeout: 130_000,
  });
  if (filters.articleQuery?.trim() && data.articleQuery !== filters.articleQuery.trim()) {
    throw Object.assign(new Error('Backend did not acknowledge the requested work conditions'), { code: 'FILTER_UNSUPPORTED' });
  }
  return data;
}

export async function getMessageSearchStatus(
  baseUrl?: string,
): Promise<MessageSearchStatusResponse> {
  const { data } = await api.get<MessageSearchStatusResponse>('/message-search/status', {
    params: { baseUrl },
  });
  return data;
}

export type HistoryScope = 'message' | 'recommend';
const historyPath = { message: '/message-search/history', recommend: '/message-search/recommend/history' };

export async function fetchMessageSearchHistory(
  scope: HistoryScope,
  query: string,
  limit?: number,
): Promise<MessageSearchHistoryResponse> {
  const { data } = await api.get<MessageSearchHistoryResponse>(historyPath[scope], {
    params: { q: query, ...(limit === undefined ? {} : { limit }) },
  });
  return data;
}

export async function recordMessageSearchHistory(scope: HistoryScope, query: string): Promise<void> {
  await api.post(historyPath[scope], { query });
}

export async function scopedMessageSearch(query: string, mode: MessageSearchMode, ids: number[], limit: number, baseUrl: string, signal?: AbortSignal): Promise<MessageSearchResponse> {
  const { data } = await api.post<MessageSearchResponse>('/message-search/scoped', { q: query, mode, ids, limit, baseUrl }, { signal, timeout: 130_000 });
  return data;
}
