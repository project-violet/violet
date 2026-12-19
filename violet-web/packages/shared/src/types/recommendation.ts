import type { MessageSearchRect } from './message-search.js';

export type RecommendationMethod = 'distinctive' | 'coverage';

export interface TermAdjustment {
  text: string;
  weight: number;
  required: boolean;
}

export const MAX_DIALOGUES = 8;

export interface RecommendationRequest {
  ids: number[];
  dialogue?: string | string[];
  excludeIds: number[];
  method: RecommendationMethod;
  nearby: boolean;
  minMatches: number;
  adjustments: TermAdjustment[];
  offset: number;
  limit: number;
}

export interface RecommendationTerm {
  text: string;
  seedCount: number;
  groupCount: number;
  workCount: number;
  importance: number;
}

export interface RecommendationMatch {
  term: number;
  page: number;
  rect: MessageSearchRect;
  correctness: number;
  text: string;
}

export interface RecommendedWork {
  articleId: number;
  score: number;
  matches: RecommendationMatch[];
}

export interface RecommendationScene {
  otherPages?: number[];
  articleId: number;
  page: number;
}

export interface RecommendationResponse {
  scenes: RecommendationScene[];
  dialogueCount: number;
  corpusSize: number;
  missingIds: number[];
  seedGroups: number;
  terms: RecommendationTerm[];
  total: number;
  results: RecommendedWork[];
  reused: boolean;
  elapsedMs: number;
}
