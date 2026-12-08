"use client";

import { useQuery } from "@tanstack/react-query";
import { ArrowLeft, Lock } from "lucide-react";
import Link from "next/link";
import { use } from "react";

import { ColumnAccess } from "@/components/column-access";
import { DataTable } from "@/components/data-table";
import { DatasetVersions } from "@/components/dataset-versions";
import { Alert, Badge, Card, PageHeader, Spinner } from "@/components/ui";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { formatNumber } from "@/lib/format";
import type { DatasetPreview } from "@/lib/types";

export default function DatasetPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const { currentOrg } = useAuth();
  const canManage = currentOrg?.role === "owner" || currentOrg?.role === "admin";
  const { data, isLoading, error } = useQuery({
    queryKey: ["datasets", id, "preview"],
    queryFn: () => api<DatasetPreview>(`/datasets/${id}/preview?limit=50`),
  });

  return (
    <>
      <Link href="/datasets" className="mb-4 inline-flex items-center gap-1 text-sm text-text-secondary hover:text-text">
        <ArrowLeft className="size-4" aria-hidden /> All datasets
      </Link>
      {isLoading && <Spinner label="Loading preview…" />}
      {error && <Alert>{error.message}</Alert>}
      {data && (
        <>
          <PageHeader
            title={data.dataset.name}
            description={`${formatNumber(data.dataset.row_count)} rows · table ${data.dataset.table_name} · from ${data.dataset.source_filename}${
              data.dataset.version > 1 ? ` · version ${data.dataset.version}` : ""
            }`}
          />
          <Card className="mb-6">
            <h2 className="mb-3 font-medium">Columns</h2>
            <div className="flex flex-wrap gap-2">
              {data.dataset.columns.map((c) => (
                <span key={c.name} className="rounded-lg border border-border px-2.5 py-1 text-sm" title={`Original header: ${c.original_name}`}>
                  {c.name in data.dataset.restricted_columns && (
                    <Lock className="mr-1 inline size-3.5 text-warning" aria-label="Restricted" />
                  )}
                  <span className="font-mono">{c.name}</span> <Badge tone="accent">{c.type}</Badge>
                </span>
              ))}
            </div>
            {data.dataset.hidden_column_count > 0 && (
              <p className="mt-3 flex items-center gap-1.5 text-sm text-text-secondary">
                <Lock className="size-4" aria-hidden />
                {data.dataset.hidden_column_count} restricted column{data.dataset.hidden_column_count > 1 ? "s are" : " is"} hidden
                from you. Ask an owner or admin if you need access.
              </p>
            )}
          </Card>
          {canManage && <DatasetVersions dataset={data.dataset} />}
          {/* keyed by version: a newer upload may drop restricted columns */}
          {canManage && <ColumnAccess key={data.dataset.version} dataset={data.dataset} />}
          <h2 className="mb-3 font-medium">First {data.rows.length} rows</h2>
          <DataTable
            columns={data.dataset.columns.map((c) => c.name)}
            rows={data.rows.map((r) => data.dataset.columns.map((c) => r[c.name]))}
            maxHeight={560}
          />
        </>
      )}
    </>
  );
}
