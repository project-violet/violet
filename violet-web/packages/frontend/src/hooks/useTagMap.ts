import { useInfiniteQuery, useQuery } from '@tanstack/react-query';
import { isRouteAvailable } from '../api/client';
import { fetchTagAtlas, fetchTagWorks, fetchMapTitles, tagMapReady, type MapFilter } from '../api/tag-map';

export function useTagMapStatus() {
  return useQuery({
    queryKey: ['tag-map', 'status'],
    queryFn: ({ signal }) => tagMapReady(signal),
    enabled: isRouteAvailable('/tag-map'),
    retry: false,
    staleTime: 60000,
  });
}

export function useTagAtlas(available: boolean) {
  return useQuery({
    queryKey: ['tag-map', 'map'],
    queryFn: ({ signal }) => fetchTagAtlas(signal),
    enabled: available,
  });
}

export function useTagWorks(tag: number, filter: MapFilter) {
  return useInfiniteQuery({
    queryKey: ['tag-map', 'works', tag, filter],
    queryFn: ({ signal, pageParam }) => fetchTagWorks(tag, pageParam, filter, signal),
    initialPageParam: null as number | null,
    getNextPageParam: (page) => page.next,
  });
}

export function useMapTitles(q: string, filter: MapFilter) {
  return useQuery({
    queryKey: ['tag-map', 'titles', q, filter],
    queryFn: ({ signal }) => fetchMapTitles(q, filter, signal),
    enabled: q.length >= 2,
  });
}
