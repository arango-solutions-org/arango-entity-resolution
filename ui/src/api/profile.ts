import { fetchApi } from "./client";

export interface FieldStats {
  sampled: number;
  distinct: number;
  cardinality: number;
  avg_length: number;
  avg_tokens: number;
}

export interface FieldConfig {
  field: string;
  type: string;
  algorithm: string;
  transformers: string[];
  agreement_threshold: number;
  m_prior: number;
  u_prior: number;
  weight: number;
}

/** A standard format recognised by the column-fingerprints library. */
export interface FieldFingerprint {
  id: string;
  label: string;
  standard: string;
  match_rate: number;
  header_matched: boolean;
  pii_level: string;
}

export interface FieldProfile {
  type: string;
  completeness: number;
  stats: FieldStats;
  config: FieldConfig;
  samples: string[];
  fingerprint?: FieldFingerprint | null;
}

export interface EmittedSimilarityConfig {
  similarity: {
    algorithm: string;
    field_weights: Record<string, number>;
    field_algorithms: Record<string, string>;
    transformers: Record<string, string[]>;
    agreement_thresholds: Record<string, number>;
  };
  excluded_fields?: Record<string, string>;
}

export interface ProfileResponse {
  collection: string;
  sampled_docs: number;
  fields: Record<string, FieldProfile>;
  config?: EmittedSimilarityConfig;
}

export function getProfile(
  collection: string,
  opts?: { sampleSize?: number; emitConfig?: boolean },
) {
  const search = new URLSearchParams();
  if (opts?.sampleSize) search.set("sample_size", String(opts.sampleSize));
  if (opts?.emitConfig) search.set("emit_config", "true");
  const qs = search.toString();
  return fetchApi<ProfileResponse>(
    `/api/profile/${collection}${qs ? `?${qs}` : ""}`,
  );
}
