import type { MapTitle, TagAtlas, TagWorks } from '@violet-web/shared';
import { api } from './client';

export interface MapFilter {
  language: string;
  exclude: string[];
}

export async function tagMapReady(signal: AbortSignal) {
  return (await api.get<{ available: boolean }>('/tag-map/status', { signal })).data.available;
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
