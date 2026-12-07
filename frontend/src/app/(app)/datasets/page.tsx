"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { FileSpreadsheet, MessageSquareText, Trash2, Upload } from "lucide-react";
import Link from "next/link";
import { useRef, useState } from "react";

import { ConnectionsPanel } from "@/components/connections-panel";
import { Alert, Button, Card, PageHeader, Spinner } from "@/components/ui";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { formatDate, formatNumber } from "@/lib/format";
import type { Dataset } from "@/lib/types";

function UploadCard() {
  const queryClient = useQueryClient();
  const fileInput = useRef<HTMLInputElement>(null);
  const [file, setFile] = useState<File | null>(null);
  const [name, setName] = useState("");

  const upload = useMutation({
    mutationFn: () => {
      const form = new FormData();
      form.append("file", file!);
      if (name.trim()) form.append("name", name.trim());
      return api<Dataset>("/datasets/upload", { form });
    },
    onSuccess: () => {
      setFile(null);
      setName("");
      if (fileInput.current) fileInput.current.value = "";
      queryClient.invalidateQueries({ queryKey: ["datasets"] });
    },
  });

  return (
    <Card className="mb-6">
      <h2 className="font-medium">Upload data</h2>
      <p className="mt-1 mb-4 text-sm text-text-secondary">
        CSV or Excel (.xlsx), up to 10 MB. Each file becomes a table you can ask questions about.
      </p>
      <form
        className="flex flex-wrap items-end gap-3"
        onSubmit={(e) => {
          e.preventDefault();
          if (file) upload.mutate();
        }}
      >
        <label className="flex min-w-56 flex-1 cursor-pointer items-center gap-2 rounded-lg border border-dashed border-border px-3 py-2 text-sm text-text-secondary hover:border-accent">
          <FileSpreadsheet className="size-4 shrink-0" aria-hidden />
          <span className="truncate">{file ? file.name : "Choose a .csv or .xlsx file"}</span>
          <input
            ref={fileInput}
            type="file"
            accept=".csv,.xlsx"
            className="sr-only"
            onChange={(e) => setFile(e.target.files?.[0] ?? null)}
          />
        </label>
        <input
          aria-label="Dataset name (optional)"
          placeholder="Name (optional)"
          value={name}
          onChange={(e) => setName(e.target.value)}
          className="min-w-44 rounded-lg border border-border px-3 py-2 text-sm outline-none focus:border-accent"
        />
        <Button type="submit" disabled={!file} loading={upload.isPending}>
          <Upload className="size-4" aria-hidden /> Upload
        </Button>
      </form>
      {upload.isError && <div className="mt-3"><Alert>{upload.error.message}</Alert></div>}
      {upload.isSuccess && (
        <p className="mt-3 text-sm text-success">
          Uploaded “{upload.data.name}”: {formatNumber(upload.data.row_count)} rows.
        </p>
      )}
    </Card>
  );
}

export default function DatasetsPage() {
  const queryClient = useQueryClient();
  const { currentOrg } = useAuth();
  const canManage = currentOrg?.role === "owner" || currentOrg?.role === "admin";
  const { data, isLoading, error } = useQuery({
    queryKey: ["datasets"],
    queryFn: () => api<Dataset[]>("/datasets"),
  });

  const remove = useMutation({
    mutationFn: (id: string) => api<void>(`/datasets/${id}`, { method: "DELETE" }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["datasets"] }),
  });

  return (
    <>
      <PageHeader title="Datasets" description="The data your questions are answered from." />
      {canManage ? (
        <>
          <UploadCard />
          <ConnectionsPanel />
        </>
      ) : (
        <div className="mb-6"><Alert kind="info">Only owners and admins can upload or delete datasets.</Alert></div>
      )}

      {isLoading && <Spinner label="Loading datasets…" />}
      {error && <Alert>{error.message}</Alert>}
      {remove.isError && <div className="mb-3"><Alert>{remove.error.message}</Alert></div>}

      {data && data.length === 0 && (
        <Card className="text-center text-sm text-text-secondary">
          No datasets yet. Upload a CSV or Excel file to get started. Sample data is in{" "}
          <code className="rounded bg-background px-1">backend/sample_data/</code>.
        </Card>
      )}

      {data && data.length > 0 && (
        <div className="overflow-x-auto rounded-xl border border-border bg-surface">
          <table className="w-full text-sm">
            <thead className="bg-background text-left text-text-secondary">
              <tr>
                <th scope="col" className="px-4 py-2.5 font-medium">Name</th>
                <th scope="col" className="px-4 py-2.5 font-medium">Table</th>
                <th scope="col" className="px-4 py-2.5 text-right font-medium">Rows</th>
                <th scope="col" className="px-4 py-2.5 text-right font-medium">Columns</th>
                <th scope="col" className="px-4 py-2.5 font-medium">Uploaded</th>
                <th scope="col" className="px-4 py-2.5"><span className="sr-only">Actions</span></th>
              </tr>
            </thead>
            <tbody>
              {data.map((d) => (
                <tr key={d.id} className="border-t border-border">
                  <td className="px-4 py-3">
                    <Link href={`/datasets/${d.id}`} className="font-medium text-accent hover:underline">
                      {d.name}
                    </Link>
                    <p className="text-xs text-text-muted">{d.source_filename}</p>
                  </td>
                  <td className="px-4 py-3 font-mono text-xs">{d.table_name}</td>
                  <td className="px-4 py-3 text-right tabular-nums">{formatNumber(d.row_count)}</td>
                  <td className="px-4 py-3 text-right tabular-nums">{d.columns.length}</td>
                  <td className="px-4 py-3 whitespace-nowrap text-text-secondary">{formatDate(d.created_at)}</td>
                  <td className="px-4 py-3 text-right whitespace-nowrap">
                    <Link
                      href={`/ask?dataset=${d.id}`}
                      className="mr-1 inline-flex items-center gap-1.5 rounded-lg px-3 py-2 text-sm font-medium text-accent hover:bg-accent-soft"
                    >
                      <MessageSquareText className="size-4" aria-hidden /> Ask
                    </Link>
                    {canManage && (
                      <Button
                        variant="ghost"
                        aria-label={`Delete ${d.name}`}
                        loading={remove.isPending && remove.variables === d.id}
                        onClick={() => {
                          if (confirm(`Delete “${d.name}”? Its table and all rows will be removed.`)) remove.mutate(d.id);
                        }}
                      >
                        <Trash2 className="size-4" aria-hidden />
                      </Button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}
