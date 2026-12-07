import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  getThresholds,
  optimizeThresholds,
  type BandOptimization,
} from "../../api/review";
import { LoadingSpinner } from "../shared/LoadingSpinner";

interface ThresholdBannerProps {
  collection: string;
}

function outcome(result: BandOptimization): string {
  if (result.applied) {
    return (
      `Set the band to ${result.low_threshold.toFixed(2)}-${result.high_threshold.toFixed(2)} ` +
      `for the next run, from ${result.human_verdicts} reviewed pairs ` +
      `(${result.scored_errors} the matcher got wrong).`
    );
  }
  return result.warning ?? "No band was saved.";
}

export function ThresholdBanner({ collection }: ThresholdBannerProps) {
  const [optimizing, setOptimizing] = useState(false);
  const [result, setResult] = useState<BandOptimization | null>(null);
  const [error, setError] = useState<string | null>(null);

  const { data, refetch, isLoading } = useQuery({
    queryKey: ["thresholds", collection],
    queryFn: () => getThresholds(collection),
    enabled: !!collection,
  });

  async function handleOptimize() {
    setOptimizing(true);
    setError(null);
    try {
      setResult(await optimizeThresholds(collection));
      await refetch();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Optimization failed");
    } finally {
      setOptimizing(false);
    }
  }

  if (isLoading || !data) {
    return (
      <div className="rounded-lg border border-indigo-100 bg-indigo-50 p-4 dark:border-indigo-900 dark:bg-indigo-950/40">
        <LoadingSpinner size="sm" />
      </div>
    );
  }

  const configured = data.source === "configured";

  return (
    <div className="space-y-2 rounded-lg border border-indigo-100 bg-indigo-50 px-5 py-3 dark:border-indigo-900 dark:bg-indigo-950/40">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div className="space-y-0.5">
          <p className="text-sm font-medium text-indigo-900 dark:text-indigo-100">
            Review band: <span className="font-mono">{data.low_threshold.toFixed(2)}</span>
            {" - "}
            <span className="font-mono">{data.high_threshold.toFixed(2)}</span>
            <span className="ml-2 text-xs font-normal text-indigo-700 dark:text-indigo-300">
              {configured ? "set for the next run" : "the unmeasured default"}
            </span>
          </p>
          <p className="text-xs text-indigo-700 dark:text-indigo-300">
            Pairs scoring inside the band go to the LLM, when one is configured;
            the rest are decided by score. Optimize chooses the band from the
            pairs reviewers have decided, and needs 20 the matcher got wrong.
          </p>
        </div>

        <button
          onClick={handleOptimize}
          disabled={optimizing}
          className="inline-flex items-center gap-1.5 rounded-md bg-indigo-600 px-3 py-1.5 text-sm font-medium text-white shadow-sm hover:bg-indigo-700 disabled:opacity-50"
        >
          {optimizing ? (
            <>
              <LoadingSpinner size="sm" className="text-white" />
              Optimizing…
            </>
          ) : (
            "Optimize Thresholds"
          )}
        </button>
      </div>
      {result && (
        <p
          role="status"
          className={
            result.applied
              ? "text-xs text-green-700 dark:text-green-300"
              : "text-xs text-amber-700 dark:text-amber-300"
          }
        >
          {outcome(result)}
        </p>
      )}
      {error && (
        <p role="alert" className="text-xs text-red-700 dark:text-red-300">
          {error}
        </p>
      )}
    </div>
  );
}
