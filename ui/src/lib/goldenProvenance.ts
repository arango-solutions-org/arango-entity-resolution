import type { FieldProvenance } from "../api/golden";

/** One golden-record field's provenance, as the golden record views show it. */
export interface ViewProvenance {
  /** Which record the value came from: its source system and key when known. */
  source: string;
  /** Kept for views that score a value; the survivorship engine does not. */
  confidence: number;
  /** The survivorship rule that chose the value. */
  strategy?: string;
  /** How far the members agreed, e.g. "3 agree" or "3 values". */
  agreement?: string;
}

function recordKey(id: string): string {
  const slash = id.indexOf("/");
  return slash >= 0 ? id.slice(slash + 1) : id;
}

/**
 * Adapt the survivorship engine's provenance (`fieldProvenance` on a stored
 * golden record, `provenance` in a survivorship preview) to the view's shape.
 *
 * The engine records the chosen member's id; the source records, when given,
 * turn that into a label a steward recognises, such as "crm · 31".
 */
export function adaptFieldProvenance(
  provenance: Record<string, FieldProvenance> | undefined | null,
  sources: Record<string, unknown>[] = [],
): Record<string, ViewProvenance> {
  const byKey = new Map<string, Record<string, unknown>>();
  for (const s of sources) {
    if (typeof s._id === "string") byKey.set(s._id, s);
    if (s._key != null) byKey.set(String(s._key), s);
  }
  const out: Record<string, ViewProvenance> = {};
  for (const [field, p] of Object.entries(provenance ?? {})) {
    if (!p || typeof p !== "object") continue;
    const chosen = p.chosenFrom ? String(p.chosenFrom) : "";
    const key = recordKey(chosen);
    const member = byKey.get(chosen) ?? byKey.get(key);
    const system = member ? (member.source ?? member._source) : undefined;
    const distinct = p.distinctValues ?? 1;
    out[field] = {
      source: chosen ? (system != null ? `${String(system)} · ${key}` : key) : "—",
      confidence: 0,
      strategy: p.strategy,
      agreement:
        distinct > 1 ? `${distinct} values` : p.sources ? `${p.sources} agree` : undefined,
    };
  }
  return out;
}
