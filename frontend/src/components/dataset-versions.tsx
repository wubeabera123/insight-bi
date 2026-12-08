"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Eye, History, RotateCcw, TriangleAlert, Upload } from "lucide-react";
import { useRef, useState } from "react";

import { DataTable } from "@/components/data-table";
import { Alert, Badge, Button, Card, Spinner } from "@/components/ui";
import { api } from "@/lib/api";
import { formatDate, formatNumber } from "@/lib/format";
import type { ColumnChanges, Dataset, DatasetVersion, ReplaceResult, VersionPreview } from "@/lib/types";

const rows = (n: number) => `${formatNumber(n)} row${n === 1 ? "" : "s"}`;

/** What the new file changes, shown before the data is replaced. */
function ChangesSummary({ changes }: { changes: ColumnChanges }) {
  const diff = changes.new_rows - changes.old_rows;
  return (
    <ul className="space-y-1.5 text-sm">
      <li>
        {rows(changes.old_rows)} → <span className="font-medium">{rows(changes.new_rows)}</span>
        {diff !== 0 && <span className="text-text-muted"> ({diff > 0 ? "+" : ""}{formatNumber(diff)})</span>}
      </li>
      {changes.added.length > 0 && <li>New columns: {changes.added.join(", ")}</li>}
      {changes.retyped.map((r) => (
        <li key={r.column}>
          {r.column}: {r.old} → {r.new}
        </li>
      ))}
      {changes.removed.length > 0 && (
        <li className="text-danger">
          <TriangleAlert className="mr-1 inline size-4" aria-hidden />
          Missing from the new file: {changes.removed.join(", ")}
          {changes.affected_tiles.length > 0 && (
            <span className="block pl-5 text-text-secondary">
              These dashboard tiles use them and will stop working: {changes.affected_tiles.join(", ")}
            </span>
          )}
        </li>
      )}
      {changes.added.length + changes.removed.length + changes.retyped.length === 0 && (
        <li className="text-text-secondary">Same columns as now.</li>
      )}
    </ul>
  );
}

/** Owners/admins: upload newer data for this dataset (same dataset, so dashboards keep working),
 * and browse or restore the earlier data. */
export function DatasetVersions({ dataset }: { dataset: Dataset }) {
  const queryClient = useQueryClient();
  const fileInput = useRef<HTMLInputElement>(null);
  const [file, setFile] = useState<File | null>(null);
  const [previewId, setPreviewId] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const fromDatabase = !!dataset.connection_id;

  const versions = useQuery({
    queryKey: ["datasets", dataset.id, "versions", dataset.version],
    queryFn: () => api<DatasetVersion[]>(`/datasets/${dataset.id}/versions`),
  });
  const preview = useQuery({
    queryKey: ["datasets", dataset.id, "versions", previewId, "preview"],
    queryFn: () => api<VersionPreview>(`/datasets/${dataset.id}/versions/${previewId}/preview`),
    enabled: !!previewId,
  });

  const form = (f: File, extra?: Record<string, string>) => {
    const data = new FormData();
    data.append("file", f);
    Object.entries(extra ?? {}).forEach(([k, v]) => data.append(k, v));
    return data;
  };
  const check = useMutation({
    mutationFn: (f: File) => api<ColumnChanges>(`/datasets/${dataset.id}/versions/check`, { form: form(f) }),
  });
  const reset = () => {
    setFile(null);
    check.reset();
    if (fileInput.current) fileInput.current.value = "";
  };
  const refresh = () => queryClient.invalidateQueries({ queryKey: ["datasets"] });
  const replace = useMutation({
    mutationFn: ({ f, allowRemoved }: { f: File; allowRemoved: boolean }) =>
      api<ReplaceResult>(`/datasets/${dataset.id}/versions`, { form: form(f, { allow_removed: String(allowRemoved) }) }),
    onSuccess: (result) => {
      reset();
      setPreviewId(null);
      setDone(`Version ${result.dataset.version} is now the data (${rows(result.dataset.row_count)}). The previous data is kept below.`);
      refresh();
    },
  });
  const restore = useMutation({
    mutationFn: (v: DatasetVersion) => api<Dataset>(`/datasets/${dataset.id}/versions/${v.id}/restore`, { method: "POST" }),
    onSuccess: (result, v) => {
      setPreviewId(null);
      setDone(`Restored the data of version ${v.version} as version ${result.version}.`);
      refresh();
    },
  });

  const changes = check.data;
  const busy = check.isPending || replace.isPending || restore.isPending;

  return (
    <Card className="mb-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="flex items-center gap-2 font-medium">
            <History className="size-4 text-text-muted" aria-hidden /> Data versions
          </h2>
          <p className="mt-1 text-sm text-text-secondary">
            {fromDatabase
              ? "This dataset is imported from a database: Sync on the Connections page refreshes it."
              : "Upload a newer file to replace the data. Dashboards, History and column access keep working, and the previous data is kept."}
          </p>
        </div>
        {!fromDatabase && (
          <>
            <input
              ref={fileInput}
              type="file"
              accept=".csv,.xlsx"
              className="sr-only"
              aria-label="Newer data file"
              onChange={(e) => {
                const f = e.target.files?.[0];
                if (!f) return;
                setDone(null);
                setFile(f);
                check.mutate(f);
              }}
            />
            <Button variant="secondary" disabled={busy} onClick={() => fileInput.current?.click()}>
              <Upload className="size-4" aria-hidden /> Upload newer data
            </Button>
          </>
        )}
      </div>

      {check.isPending && <div className="mt-4"><Spinner label={`Reading ${file?.name}…`} /></div>}
      {check.isError && <div className="mt-4"><Alert>{check.error.message}</Alert></div>}
      {file && changes && (
        <div className="mt-4 rounded-lg border border-border bg-background p-4">
          <p className="mb-2 text-sm font-medium">Replace the data with {file.name}?</p>
          <ChangesSummary changes={changes} />
          {replace.isError && <div className="mt-3"><Alert>{replace.error.message}</Alert></div>}
          <div className="mt-4 flex flex-wrap gap-2">
            <Button
              variant={changes.removed.length ? "danger" : "primary"}
              loading={replace.isPending}
              onClick={() => replace.mutate({ f: file, allowRemoved: changes.removed.length > 0 })}
            >
              {changes.removed.length ? "Replace anyway" : "Replace data"}
            </Button>
            <Button variant="secondary" disabled={replace.isPending} onClick={reset}>
              Cancel
            </Button>
          </div>
        </div>
      )}
      {done && <div className="mt-4"><Alert kind="info">{done}</Alert></div>}
      {restore.isError && <div className="mt-4"><Alert>{restore.error.message}</Alert></div>}

      {versions.data && versions.data.length > 0 && (
        <div className="mt-4 overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="text-xs text-text-muted">
              <tr>
                <th className="py-2 pr-3 font-medium">Version</th>
                <th className="py-2 pr-3 font-medium">File</th>
                <th className="py-2 pr-3 font-medium">Rows</th>
                <th className="py-2 pr-3 font-medium">Uploaded</th>
                <th className="py-2 font-medium"><span className="sr-only">Actions</span></th>
              </tr>
            </thead>
            <tbody>
              {versions.data.map((v) => (
                <tr key={v.id} className="border-t border-border align-top">
                  <td className="py-2 pr-3 whitespace-nowrap">
                    v{v.version} {v.current && <Badge tone="success">Current</Badge>}
                    {v.restored_from && <span className="block text-xs text-text-muted">restored from v{v.restored_from}</span>}
                  </td>
                  <td className="max-w-56 truncate py-2 pr-3" title={v.source_filename}>{v.source_filename}</td>
                  <td className="py-2 pr-3 whitespace-nowrap">
                    {formatNumber(v.row_count)}
                    <span className="block text-xs text-text-muted">{v.column_count} columns</span>
                  </td>
                  <td className="py-2 pr-3">
                    {formatDate(v.created_at)}
                    {v.created_by && <span className="block text-xs text-text-muted">by {v.created_by}</span>}
                  </td>
                  <td className="py-2 text-right whitespace-nowrap">
                    {!v.current && !v.kept && <span className="text-xs text-text-muted">data no longer kept</span>}
                    {!v.current && v.kept && (
                      <div className="inline-flex gap-1.5">
                        <Button
                          variant="secondary"
                          className="px-2.5 py-1"
                          aria-pressed={previewId === v.id}
                          onClick={() => setPreviewId(previewId === v.id ? null : v.id)}
                        >
                          <Eye className="size-3.5" aria-hidden /> {previewId === v.id ? "Hide" : "Preview"}
                        </Button>
                        <Button
                          variant="secondary"
                          className="px-2.5 py-1"
                          disabled={busy}
                          loading={restore.isPending && restore.variables?.id === v.id}
                          onClick={() =>
                            confirm(`Restore the data of version ${v.version} (${rows(v.row_count)})? The current data is kept as an earlier version.`) &&
                            restore.mutate(v)
                          }
                        >
                          <RotateCcw className="size-3.5" aria-hidden /> Restore
                        </Button>
                      </div>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {previewId && (
        <div className="mt-4">
          {preview.isLoading && <Spinner label="Loading the earlier data…" />}
          {preview.isError && <Alert>{preview.error.message}</Alert>}
          {preview.data && (
            <>
              <p className="mb-2 text-sm font-medium">
                First {preview.data.rows.length} rows of version {preview.data.version.version}
              </p>
              <DataTable
                columns={Object.keys(preview.data.rows[0] ?? {})}
                rows={preview.data.rows.map((r) => Object.values(r))}
                maxHeight={360}
              />
            </>
          )}
        </div>
      )}
    </Card>
  );
}
