import type { Article } from './article.js';

export type MapTag = [name: string, works: number, group: number, x: number, y: number];

export interface BookmarkTagCounts {
  population: number;
  matched: number;
  counts: [tag: number, works: number][];
}

export interface MapGroup {
  name: string | null;
  short: string | null;
  description: string | null;
  examples: string;
  hue: number;
  members: number[];
  similar: [group: number, cosine: number][];
}

export interface TagAtlas {
  points: (MapTag | null)[];
  aliases: [word: string, tag: number][];
  groups: MapGroup[];
  rings: { group: number; count: number; tag: number; loop: [number, number][] }[];
}

export interface TagWorks {
  links: [tag: number, shared: number][];
  articles: Article[];
  next: number | null;
}

export type MapTitle = Pick<Article, 'Id' | 'Title'>;

export interface MapQuery {
  tags: number[];
  groups: number[];
  match: 'any' | 'all';
  sort: 'similar' | 'personal' | 'latest';
  hideSaved: boolean;
}

export interface ArtistScope {
  artist?: string;
  year?: number;
}

export interface ArtistRequest extends ArtistScope {
  language: string;
  exclude: string[];
  bookmarks: number[];
}

export interface ArtistEntry {
  name: string;
  count: number;
}

export interface ArtistResult {
  directory?: ArtistEntry[];
  profile?: BookmarkTagCounts & {
    name: string;
    years: { year: number; count: number; tags: number[] }[];
    affinity: number | null;
  };
  suggestions: (ArtistEntry & { similarity: number; shared?: number[]; previews?: MapTitle[] })[];
  hasTaste: boolean;
}

export type ArtistView = 'works' | 'similar' | 'artists';

export interface MapSearchRequest extends MapQuery, ArtistRequest {
  similarToArtist?: boolean;
  offset: number;
}

export interface MapSearchPage {
  items: { article: Article; matched: number; score: number; evidence: number[] }[];
  links: TagWorks['links'];
  total: number;
  next: number | null;
  personalized: boolean;
}

export interface MapNeighbor extends MapTitle {
  rank: number;
  score: number;
  shared: number[];
}

export interface MapWork extends MapTitle {
  artists?: string[];
  tags: { id: number; hits: number }[];
  neighbors: MapNeighbor[];
}
