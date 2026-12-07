import { fetchApi } from "./client";

export interface ReviewVerdict {
  key_a: string;
  key_b: string;
  score: number;
  decision?: string;
  confidence?: number;
  source?: string;
}

/** Display shape for a pair in the review queue (derived from a verdict). */
export interface ReviewPairSummary {
  key_a: string;
  key_b: string;
  /** The score the pair was judged at; null when none was stored. */
  score: number | null;
  status: string;
  /** The model's decision, when the stored verdict is the model's. */
  llm_verdict?: string;
  llm_confidence?: number;
  /** The model's stated reason. */
  llm_reasoning?: string;
  model?: string;
  /** A person's decision, when the stored verdict is a person's. */
  human_verdict?: string;
  source?: string;
  reviewer?: string;
  ts?: number;
}

/** A verdict as `GET /api/review/{collection}` returns it (FeedbackStore fields). */
export interface StoredVerdict {
  key_a: string;
  key_b: string;
  score?: number | null;
  decision?: string;
  status?: string;
  confidence?: number;
  source?: string;
  model?: string | null;
  reasoning?: string | null;
  reviewer?: string | null;
  ts?: number;
  llm_verdict?: string;
  llm_confidence?: number;
}

/**
 * The review card's view of a stored verdict.
 *
 * The store records who decided in `source` and what in `decision`. The card
 * read the model's decision from `llm_verdict`, which nothing writes, so
 * through 3.15.0 a pair the model rejected showed no verdict at all and looked
 * like a proposed match.
 */
export function toPairView(v: StoredVerdict): ReviewPairSummary {
  const byModel = v.source === "llm";
  const byPerson = v.source === "human";
  return {
    key_a: v.key_a,
    key_b: v.key_b,
    score: v.score ?? null,
    status: v.status ?? v.decision ?? "pending",
    llm_verdict: v.llm_verdict ?? (byModel ? v.decision : undefined),
    llm_confidence: v.llm_confidence ?? (byModel ? v.confidence : undefined),
    llm_reasoning: byModel ? (v.reasoning ?? undefined) : undefined,
    model: byModel ? (v.model ?? undefined) : undefined,
    human_verdict: byPerson ? v.decision : undefined,
    source: v.source,
    reviewer: v.reviewer ?? undefined,
    ts: v.ts,
  };
}

export interface ReviewFilters {
  status?: string;
  min_score?: number;
  max_score?: number;
  source?: string;
  sort_by?: string;
  sort_order?: string;
  limit?: number;
  offset?: number;
}

export interface ReviewQueueResponse {
  verdicts: ReviewVerdict[];
  total: number;
  offset: number;
  limit: number;
}

export interface ReviewDecisionCount {
  decision: string;
  count: number;
  avg_score?: number;
  avg_confidence?: number;
}

export interface ReviewStats {
  by_decision: ReviewDecisionCount[];
  total: number;
  /** Verdicts that decided neither match nor no_match. */
  pending?: number;
  /** Verdicts that decided match or no_match. */
  resolved?: number;
}

export interface ReviewPairDetail {
  key_a: string;
  key_b: string;
  record_a: Record<string, unknown>;
  record_b: Record<string, unknown>;
  overall_score: number;
  field_scores: Record<string, number>;
  llm_verdict?: string;
  llm_confidence?: number;
  llm_reasoning?: string;
}

export interface VerdictRequest {
  decision: "match" | "no_match";
  confidence?: number;
  notes?: string;
}

/** The review band the next pipeline run uses. */
export interface ThresholdInfo {
  low_threshold: number;
  high_threshold: number;
  /** "configured" when the latest run's config sets it; "default" otherwise. */
  source?: string;
  run_id?: string | null;
}

/** What Optimize Thresholds found, and whether it saved the band. */
export interface BandOptimization {
  low_threshold: number;
  high_threshold: number;
  /** "labelled_errors" when derived from reviewers' verdicts; "default" when declined. */
  method: string;
  applied: boolean;
  human_verdicts: number;
  scored_errors: number;
  match_threshold: number;
  warning?: string | null;
  run_id?: string | null;
}

export function getReviewQueue(collection: string, filters?: ReviewFilters) {
  const search = new URLSearchParams();
  if (filters) {
    Object.entries(filters).forEach(([k, v]) => {
      if (v != null) search.set(k, String(v));
    });
  }
  const qs = search.toString();
  return fetchApi<ReviewQueueResponse>(
    `/api/review/${collection}${qs ? `?${qs}` : ""}`,
  );
}

export function getReviewStats(collection: string) {
  return fetchApi<ReviewStats>(`/api/review/${collection}/stats`);
}

export function getReviewPair(
  collection: string,
  keyA: string,
  keyB: string,
) {
  return fetchApi<ReviewPairDetail>(
    `/api/review/${collection}/pair/${keyA}/${keyB}`,
  );
}

export function submitVerdict(
  collection: string,
  keyA: string,
  keyB: string,
  verdict: VerdictRequest,
) {
  return fetchApi<{ ok: boolean }>(
    `/api/review/${collection}/pair/${keyA}/${keyB}/verdict`,
    { method: "POST", body: JSON.stringify(verdict) },
  );
}

export interface BatchVerdictItem {
  key_a: string;
  key_b: string;
  decision: "match" | "no_match";
  confidence?: number;
}

export interface BatchVerdictResponse {
  status: string;
  count: number;
  applied: number;
  clusters_changed: string[];
  results: { key_a: string; key_b: string; applied?: string | null; error?: string }[];
}

export function batchVerdict(collection: string, verdicts: BatchVerdictItem[]) {
  return fetchApi<BatchVerdictResponse>(`/api/review/${collection}/batch-verdict`, {
    method: "POST",
    body: JSON.stringify({ verdicts }),
  });
}

/** URL for the CSV export of the (optionally filtered) review queue. */
export function reviewCsvUrl(collection: string, filters?: ReviewFilters) {
  const search = new URLSearchParams();
  if (filters) {
    for (const [k, v] of Object.entries(filters)) {
      if (v != null && k !== "limit" && k !== "offset") search.set(k, String(v));
    }
  }
  const qs = search.toString();
  return `/api/review/${collection}/export.csv${qs ? `?${qs}` : ""}`;
}

export function optimizeThresholds(collection: string) {
  return fetchApi<BandOptimization>(`/api/review/${collection}/optimize`, {
    method: "POST",
  });
}

export function getThresholds(collection: string) {
  return fetchApi<ThresholdInfo>(`/api/review/${collection}/thresholds`);
}
