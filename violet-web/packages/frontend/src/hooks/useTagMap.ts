import type { ArtistScope, ArtistView, MapQuery, MapSearchPage } from '@violet-web/shared';
import { skipToken, useInfiniteQuery, useQuery, useQueryClient } from '@tanstack/react-query';
import { getBookmarkArticles } from '../api/bookmarks';
import { countBookmarks } from '../components/tag-map/taste';
import { isRouteAvailable } from '../api/client';
import {
  fetchArtists, fetchBookmarkCounts, fetchMapResults, fetchTagAtlas, fetchTagWorks, fetchMapTitles, fetchMapWork, tagMapReady, type MapFilter,
} from '../api/tag-map';

// Share the read between the overlay and the ranking request. Bookmark edits invalidate this prefix.
function useMapBookmarks() {
  const client = useQueryClient();
  return () => client.fetchQuery({
    queryKey: ['bookmarkArticles', 'map-source'],
    queryFn: () => getBookmarkArticles(),
    staleTime: 15000,
    gcTime: 15000,
  });
}

export function useBookmarkCounts(enabled: boolean) {
  const load = useMapBookmarks();
  return useQuery({
    // Bookmark edits already invalidate this prefix, including changes from cards.
    queryKey: ['bookmarkArticles', 'tag-map-taste'],
    queryFn: async ({ signal }) => {
      const bookmarks = await load();
      return countBookmarks(bookmarks, (ids) => fetchBookmarkCounts(ids, signal));
    },
    enabled,
    staleTime: 0,
    gcTime: 0,
    retry: false,
  });
}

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

function savedIds(rows: { Article: string }[]) {
  return [...new Set(rows.map(b => Number(b.Article))
    .filter(id => Number.isSafeInteger(id) && id > 0 && id <= 0xffffffff))];
}

export function useMapArtists(enabled: boolean, filter: MapFilter, scope: ArtistScope = {}) {
  const load = useMapBookmarks();
  return useQuery({
    queryKey: ['bookmarkArticles', 'map-artists', filter, scope],
    queryFn: async ({ signal }) => {
      // Keep the directory and artist map usable when the bookmark server is offline.
      const bookmarks = await load().then(savedIds, () => []);
      return fetchArtists({ ...filter, ...scope, bookmarks }, signal);
    },
    enabled,
    retry: false,
    gcTime: 0,
    staleTime: 15000,
  });
}

export function useMapResults(query: MapQuery, filter: MapFilter, search: boolean, scope: ArtistScope = {}, view: ArtistView = 'works') {
  const load = useMapBookmarks();
  const personal = query.sort === 'personal' || query.hideSaved;
  const last = query.tags.at(-1);
  const enabled = view !== 'artists' && (search ? !!(scope.artist || query.groups.length || query.tags.length) : last !== undefined);
  return useInfiniteQuery({
    queryKey: [personal ? 'bookmarkArticles' : 'tag-map', 'map-results', search, query, filter, scope, view],
    queryFn: !enabled ? skipToken : async ({ signal, pageParam }): Promise<MapSearchPage> => {
      if (!search) {
        const page = await fetchTagWorks(last!, pageParam || null, filter, signal);
        return {
          items: page.articles.map(article => ({ article, matched: 1, score: 0, evidence: [] })),
          total: page.articles.length, links: page.links, next: page.next, personalized: false,
        };
      }
      const bookmarks = personal ? savedIds(await load()) : [];
      return fetchMapResults({ ...query, ...filter, ...scope, similarToArtist: view === 'similar' || undefined, bookmarks, offset: pageParam }, signal);
    },
    initialPageParam: 0,
    getNextPageParam: page => page.next,
    gcTime: personal ? 0 : 60000,
    staleTime: personal ? 0 : 60000,
    retry: false,
  });
}

export function useMapTitles(q: string, filter: MapFilter) {
  return useQuery({
    queryKey: ['tag-map', 'titles', q, filter],
    queryFn: ({ signal }) => fetchMapTitles(q, filter, signal),
    enabled: q.length >= 2,
  });
}

export function useMapWork(id: number, filter: MapFilter) {
  return useQuery({
    queryKey: ['tag-map', 'work', id, filter],
    queryFn: ({ signal }) => fetchMapWork(id, filter, signal),
    staleTime: 60000,
    retry: false,
  });
}
