import { describe, it, expect } from "vitest";
import { reviewCsvUrl, toPairView } from "./review";

describe("reviewCsvUrl", () => {
  it("builds a plain URL with no filters", () => {
    expect(reviewCsvUrl("customers")).toBe("/api/review/customers/export.csv");
  });

  it("includes filter params but omits pagination", () => {
    const url = reviewCsvUrl("customers", {
      status: "match",
      min_score: 0.7,
      limit: 10,
      offset: 20,
    });
    expect(url).toContain("/api/review/customers/export.csv?");
    expect(url).toContain("status=match");
    expect(url).toContain("min_score=0.7");
    expect(url).not.toContain("limit");
    expect(url).not.toContain("offset");
  });
});

describe("toPairView", () => {
  const base = { key_a: "19", key_b: "37", score: 0.5768, confidence: 0.8, ts: 1 };

  it("shows a model's rejection as the model's verdict, with its reason", () => {
    const view = toPairView({
      ...base, decision: "no_match", source: "llm",
      model: "ollama/llama3.1:8b", reasoning: "different companies",
    });
    expect(view.llm_verdict).toBe("no_match");
    expect(view.llm_confidence).toBe(0.8);
    expect(view.llm_reasoning).toBe("different companies");
    expect(view.model).toBe("ollama/llama3.1:8b");
    expect(view.human_verdict).toBeUndefined();
  });

  it("keeps the score the pair was judged at, and no score when none was stored", () => {
    expect(toPairView({ ...base, decision: "match", source: "llm" }).score).toBe(0.5768);
    expect(toPairView({ ...base, score: null, decision: "match", source: "human" }).score).toBeNull();
  });

  it("shows a person's verdict as the reviewer's, never as the model's", () => {
    const view = toPairView({ ...base, decision: "match", source: "human", reviewer: "ana" });
    expect(view.human_verdict).toBe("match");
    expect(view.reviewer).toBe("ana");
    expect(view.llm_verdict).toBeUndefined();
    expect(view.llm_reasoning).toBeUndefined();
  });
});
