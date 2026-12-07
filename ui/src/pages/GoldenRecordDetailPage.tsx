import { useParams, Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { ArrowLeft, Trophy } from "lucide-react";
import { getGoldenRecord, getProvenance } from "../api/golden";
import { GoldenRecordView } from "../components/golden/GoldenRecordView";
import { SourceRecords } from "../components/golden/SourceRecords";
import { adaptFieldProvenance } from "../lib/goldenProvenance";
import { LoadingSpinner } from "../components/shared/LoadingSpinner";
import { EmptyState } from "../components/shared/EmptyState";

export function GoldenRecordDetailPage() {
  const { collection, key } = useParams<{
    collection: string;
    key: string;
  }>();

  const goldenQuery = useQuery({
    queryKey: ["golden-record", collection, key],
    queryFn: () => getGoldenRecord(collection!, key!),
    enabled: !!collection && !!key,
  });

  const provenanceQuery = useQuery({
    queryKey: ["golden-provenance", collection, key],
    queryFn: () => getProvenance(collection!, key!),
    enabled: !!collection && !!key,
  });

  if (!collection || !key) {
    return (
      <EmptyState
        icon={Trophy}
        title="Missing parameters"
        description="Collection and key are required to view a golden record."
      />
    );
  }

  if (goldenQuery.isLoading || provenanceQuery.isLoading) {
    return <LoadingSpinner className="py-16" size="lg" />;
  }

  if (goldenQuery.error) {
    return (
      <div className="rounded-md bg-red-50 px-4 py-3 text-sm text-red-700">
        {goldenQuery.error instanceof Error
          ? goldenQuery.error.message
          : "Failed to load golden record"}
      </div>
    );
  }

  const goldenRecord = goldenQuery.data;
  if (!goldenRecord) {
    return (
      <EmptyState
        icon={Trophy}
        title="Golden record not found"
        description={`No golden record found for key "${key}" in ${collection}.`}
      />
    );
  }

  const provenanceData = provenanceQuery.data;
  const sourceRecords = provenanceData?.source_records ?? [];

  const raw = goldenRecord as unknown as Record<string, unknown>;
  const {
    _key: _k,
    _id,
    _rev,
    _merged_keys,
    _strategy,
    provenance: _p,
    ...rawFields
  } = raw as Record<string, unknown> & { _strategy?: string };
  // The provenance route separates the record's values from the metadata the
  // persistence service stores beside them (cluster id, member ids, run id).
  const recordFields = provenanceData?.fields ?? rawFields;
  const provenance = adaptFieldProvenance(
    provenanceData?.field_provenance,
    sourceRecords,
  );
  const strategy = _strategy ?? (raw.mergeStrategy as string | undefined);
  const title = typeof recordFields.name === "string" ? recordFields.name : key;

  return (
    <div className="space-y-6">
      <div className="flex items-center gap-3">
        <Link
          to="/golden"
          className="rounded-md p-1 text-gray-400 dark:text-gray-500 hover:bg-gray-100 dark:hover:bg-gray-700 hover:text-gray-600"
        >
          <ArrowLeft className="h-5 w-5" />
        </Link>
        <div>
          <h1 className="text-lg font-semibold text-gray-900 dark:text-gray-100">
            Golden Record — {title}
          </h1>
          <p className="text-sm text-gray-500 dark:text-gray-400">
            Collection: {collection}
            {strategy && <> · Strategy: {strategy}</>}
            {title !== key && <> · Key: {key}</>}
          </p>
        </div>
      </div>

      <section>
        <h2 className="mb-3 text-sm font-semibold text-gray-900 dark:text-gray-100">
          Merged Fields
        </h2>
        <GoldenRecordView
          goldenRecord={recordFields}
          provenance={provenance}
          conflicts={provenanceData?.conflicts ?? []}
          sources={sourceRecords}
        />
      </section>

      {sourceRecords.length > 0 && (
        <section>
          <h2 className="mb-3 text-sm font-semibold text-gray-900 dark:text-gray-100">
            Source Records ({sourceRecords.length})
          </h2>
          <SourceRecords sourceRecords={sourceRecords} />
        </section>
      )}
    </div>
  );
}
