import type { Article } from './article.js';

export type MapTag = [name: string, works: number, group: number, x: number, y: number];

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
  initial: number;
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
