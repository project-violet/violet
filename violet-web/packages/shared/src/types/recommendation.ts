import type { MessageSearchRect } from './message-search.js';

export type RecommendationMethod = 'distinctive' | 'coverage';

export interface TermAdjustment {
  text: string;
  weight: number;
  required: boolean;
}

export interface RecommendationRequest {
  ids: number[];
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

export interface RecommendationResponse {
  corpusSize: number;
  missingIds: number[];
  seedGroups: number;
  terms: RecommendationTerm[];
  total: number;
  results: RecommendedWork[];
  reused: boolean;
  elapsedMs: number;
}
