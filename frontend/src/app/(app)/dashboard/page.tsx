"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowDown, ArrowUp, Check, Info, LayoutDashboard, MessageSquareText, Pencil, RefreshCw, Trash2, X } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { DataTable } from "@/components/data-table";
import { pickChart, ResultChart } from "@/components/result-chart";
import { ExportMenu } from "@/components/export-menu";
import { Alert, Card, PageHeader, Spinner } from "@/components/ui";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import type { DashboardTile, Dataset, TileData } from "@/lib/types";

const iconButton =
  "rounded-md p-1.5 text-text-muted hover:bg-background hover:text-text disabled:opacity-40 disabled:hover:bg-transparent";

function updatedLabel(iso: string) {
  return `Updated ${new Date(iso).toLocaleTimeString("en-US", { hour: "2-digit", minute: "2-digit" })}`;
}

function Tile({ tile, index, count, datasetNames }: { tile: DashboardTile; index: number; count: number; datasetNames: Map<string, string> }) {
  const queryClient = useQueryClient();
  const { me, currentOrg } = useAuth();
  const [editing, setEditing] = useState(false);
  const [title, setTitle] = useState(tile.title);

  const data = useQuery({
    queryKey: ["tile-data", tile.id],
    queryFn: () => api<TileData>(`/dashboard/tiles/${tile.id}/data`),
    staleTime: 60_000,
    retry: 0,
  });
  const refreshTiles = () => queryClient.invalidateQueries({ queryKey: ["dashboard-tiles"] });
  const update = useMutation({
    mutationFn: (body: { title?: string; move?: "up" | "down" }) => api(`/dashboard/tiles/${tile.id}`, { method: "PATCH", json: body }),
    onSuccess: () => {
      setEditing(false);
      refreshTiles();
    },
  });
  const remove = useMutation({
    mutationFn: () => api(`/dashboard/tiles/${tile.id}`, { method: "DELETE" }),
    onSuccess: refreshTiles,
  });

  const canRemove = tile.created_by_id === me?.user.id || currentOrg?.role === "owner" || currentOrg?.role === "admin";
  const single = tile.dataset_ids.length === 1 ? tile.dataset_ids[0] : null;
  const askHref = `/ask?q=${encodeURIComponent(tile.question)}${single ? `&dataset=${single}` : ""}`;
  const hasChart = data.data ? pickChart(data.data.columns, data.data.rows) !== null : false;

  return (
    <Card className="flex min-w-0 flex-col gap-3">
      <div className="flex items-start gap-2">
        {editing ? (
          <form
            className="flex flex-1 items-center gap-1"
            onSubmit={(e) => {
              e.preventDefault();
              if (title.trim()) update.mutate({ title: title.trim() });
            }}
          >
            <input
              autoFocus
              aria-label="Tile title"
              value={title}
              maxLength={200}
              onChange={(e) => setTitle(e.target.value)}
              className="min-w-0 flex-1 rounded-md border border-border bg-surface px-2 py-1 text-sm outline-none focus:border-accent"
            />
            <button type="submit" className={iconButton} aria-label="Save title"><Check className="size-4" /></button>
            <button type="button" className={iconButton} aria-label="Cancel" onClick={() => { setEditing(false); setTitle(tile.title); }}>
              <X className="size-4" />
            </button>
          </form>
        ) : (
          <div className="min-w-0 flex-1">
            <h2 className="font-medium">{tile.title}</h2>
            {tile.title !== tile.question && <p className="truncate text-xs text-text-muted" title={tile.question}>{tile.question}</p>}
          </div>
        )}
        {!editing && (
          <div className="flex shrink-0 items-center">
            <button className={iconButton} aria-label="Refresh" onClick={() => data.refetch()} disabled={data.isFetching}>
              <RefreshCw className={`size-4 ${data.isFetching ? "animate-spin" : ""}`} />
            </button>
            <button className={iconButton} aria-label="Move up" onClick={() => update.mutate({ move: "up" })} disabled={index === 0}>
              <ArrowUp className="size-4" />
            </button>
            <button className={iconButton} aria-label="Move down" onClick={() => update.mutate({ move: "down" })} disabled={index === count - 1}>
              <ArrowDown className="size-4" />
            </button>
            <button className={iconButton} aria-label="Rename" onClick={() => setEditing(true)}><Pencil className="size-4" /></button>
            <Link href={askHref} className={iconButton} aria-label="Open in Ask"><MessageSquareText className="size-4" /></Link>
            {canRemove && (
              <button
                className={`${iconButton} hover:text-danger`}
                aria-label="Remove tile"
                onClick={() => confirm(`Remove "${tile.title}" from the dashboard?`) && remove.mutate()}
              >
                <Trash2 className="size-4" />
              </button>
            )}
          </div>
        )}
      </div>

      <div className="min-h-24 flex-1">
        {data.isLoading && <Spinner label="Loading…" />}
        {data.isError && <Alert kind="info">{data.error.message}</Alert>}
        {data.data && data.data.rows.length === 0 && <p className="text-sm text-text-secondary">No rows right now.</p>}
        {data.data && data.data.rows.length > 0 &&
          (hasChart ? (
            <ResultChart columns={data.data.columns} rows={data.data.rows} />
          ) : (
            <DataTable columns={data.data.columns} rows={data.data.rows.slice(0, 10)} maxHeight={260} />
          ))}
      </div>

      <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-text-muted">
        <span>{tile.dataset_ids.map((id) => datasetNames.get(id)).filter(Boolean).join(" · ")}</span>
        <span>
          {data.data && updatedLabel(data.data.refreshed_at)}
          {data.data && data.data.row_count > 10 && !hasChart && ` · first 10 of ${data.data.row_count} rows`}
        </span>
      </div>
      {(update.isError || remove.isError) && <p className="text-xs text-danger">{(update.error ?? remove.error)?.message}</p>}
    </Card>
  );
}

export default function DashboardPage() {
  const tiles = useQuery({ queryKey: ["dashboard-tiles"], queryFn: () => api<DashboardTile[]>("/dashboard/tiles") });
  const datasets = useQuery({ queryKey: ["datasets"], queryFn: () => api<Dataset[]>("/datasets") });
  const datasetNames = new Map((datasets.data ?? []).map((d) => [d.id, d.name]));

  return (
    <>
      <PageHeader
        title="Dashboard"
        description="Your saved answers. Each tile re-runs its query on the latest data, instantly and without an AI call."
        actions={tiles.data && tiles.data.length > 0 ? <ExportMenu path="/export/dashboard" /> : undefined}
      />
      {tiles.isLoading && <Spinner label="Loading dashboard…" />}
      {tiles.isError && <Alert>{tiles.error.message}</Alert>}

      {tiles.data && tiles.data.length === 0 && (
        <Card className="flex flex-col items-center gap-3 py-10 text-center text-sm text-text-secondary">
          <LayoutDashboard className="size-8 text-text-muted" aria-hidden />
          <p>No tiles yet. Ask a question, then click <strong className="text-text">Save to dashboard</strong> on the answer.</p>
          <Link href="/ask" className="font-medium text-accent hover:underline">Ask a question</Link>
        </Card>
      )}

      {tiles.data && tiles.data.length > 0 && (
        <>
          <div className="grid gap-4 lg:grid-cols-2">
            {tiles.data.map((tile, i) => (
              <Tile key={tile.id} tile={tile} index={i} count={tiles.data.length} datasetNames={datasetNames} />
            ))}
          </div>
          <p className="mt-4 flex gap-2 text-xs text-text-muted">
            <Info className="mt-0.5 size-3.5 shrink-0" aria-hidden />
            Tiles show new data as it is uploaded, but keep the dates of the original question: a tile saved from
            &ldquo;last month&rdquo; in November keeps showing October.
          </p>
        </>
      )}
    </>
  );
}
