import type { ArtistRequest, ArtistResult, BookmarkTagCounts, MapSearchPage, MapSearchRequest, MapTitle, MapWork, TagAtlas, TagWorks } from '@violet-web/shared';
import { api } from './client';

export interface MapFilter {
  language: string;
  exclude: string[];
}

export async function tagMapReady(signal: AbortSignal) {
  const { data } = await api.get<{ available: boolean; workDetails?: boolean; taste?: boolean; artists?: boolean; search?: boolean }>('/tag-map/status', { signal });
  return data.available ? data : null;
}

export async function fetchBookmarkCounts(ids: number[], signal: AbortSignal) {
  return (await api.post<BookmarkTagCounts>('/tag-map/taste', { ids }, { signal })).data;
}

export async function fetchTagAtlas(signal: AbortSignal) {
  return (await api.get<TagAtlas>('/tag-map/map', { signal })).data;
}

function filters({ language, exclude }: MapFilter) {
  const params = new URLSearchParams({ language });
  for (const term of exclude) params.append('exclude', term);
  return params;
}

export async function fetchTagWorks(
  tag: number,
  before: number | null,
  filter: MapFilter,
  signal: AbortSignal,
) {
  const params = filters(filter);
  params.set('tag', String(tag));
  if (before !== null) params.set('before', String(before));
  return (await api.get<TagWorks>('/tag-map/works', { params, signal })).data;
}

export async function fetchMapTitles(q: string, filter: MapFilter, signal: AbortSignal) {
  const params = filters(filter);
  params.set('q', q);
  return (await api.get<MapTitle[]>('/tag-map/titles', { params, signal })).data;
}

export async function fetchMapWork(id: number, filter: MapFilter, signal: AbortSignal) {
  const params = filters(filter);
  params.set('id', String(id));
  const response = await api.get<MapWork>('/tag-map/work', {
    params, signal, validateStatus: (status) => status === 200 || status === 404,
  });
  return response.status === 404 ? null : response.data;
}

export async function fetchMapResults(body: MapSearchRequest, signal: AbortSignal) {
  return (await api.post<MapSearchPage>('/tag-map/search', body, { signal })).data;
}

export async function fetchArtists(body: ArtistRequest, signal: AbortSignal) {
  return (await api.post<ArtistResult>('/tag-map/artists', body, { signal })).data;
}
