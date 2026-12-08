"use client";

import { useQuery } from "@tanstack/react-query";
import { Database, RotateCcw } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { AnswerFeedback } from "@/components/answer-feedback";
import { ExportMenu } from "@/components/export-menu";
import { DatasetFilter, newestFirst } from "@/components/dataset-filter";
import { SqlBlock } from "@/components/sql-block";
import { Alert, Badge, Card, PageHeader, Spinner } from "@/components/ui";
import { api } from "@/lib/api";
import { formatDate, formatDuration, formatNumber } from "@/lib/format";
import type { AskStatus, Dataset, Feedback, QueryLog } from "@/lib/types";

const STATUS: Record<AskStatus, { label: string; tone: "success" | "danger" | "warning" | "accent" | "neutral" }> = {
  success: { label: "Answered", tone: "success" },
  failed: { label: "Failed", tone: "danger" },
  cannot_answer: { label: "Not answerable", tone: "warning" },
  about_data: { label: "About your data", tone: "accent" },
  off_topic: { label: "Off topic", tone: "neutral" },
};

const RATINGS: { value: Feedback | ""; label: string }[] = [
  { value: "", label: "All answers" },
  { value: "up", label: "Marked correct" },
  { value: "down", label: "Marked wrong" },
];

export default function HistoryPage() {
  const [datasetId, setDatasetId] = useState(""); // "" = all datasets
  const [rating, setRating] = useState<Feedback | "">("");
  const datasets = useQuery({ queryKey: ["datasets"], queryFn: () => api<Dataset[]>("/datasets") });
  const ordered = newestFirst(datasets.data);
  const names = new Map(ordered.map((d) => [d.id, d.name]));
  const { data, isLoading, error } = useQuery({
    queryKey: ["history", datasetId, rating],
    queryFn: () =>
      api<QueryLog[]>(`/ask/history?limit=50${datasetId ? `&dataset_id=${datasetId}` : ""}${rating ? `&feedback=${rating}` : ""}`),
  });

  return (
    <>
      <PageHeader title="History" description="Recent questions asked in your organization." />
      <DatasetFilter datasets={ordered} value={datasetId} onChange={setDatasetId} label="Show questions about" />
      <div className="mb-4 flex flex-wrap items-center gap-2" role="radiogroup" aria-label="Rating">
        <span className="text-xs text-text-muted">Rating:</span>
        {RATINGS.map((r) => (
          <button
            key={r.value || "all"}
            type="button"
            role="radio"
            aria-checked={rating === r.value}
            onClick={() => setRating(r.value)}
            className={`rounded-full border px-3 py-1 text-xs font-medium ${
              rating === r.value ? "border-accent bg-accent-soft text-accent" : "border-border text-text-secondary hover:text-text"
            }`}
          >
            {r.label}
          </button>
        ))}
      </div>
      {isLoading && <Spinner label="Loading history…" />}
      {error && <Alert>{error.message}</Alert>}
      {data && data.length === 0 && (
        <Card className="text-center text-sm text-text-secondary">
          {rating
            ? `No answers marked ${rating === "up" ? "correct" : "wrong"}${datasetId ? ` about "${names.get(datasetId)}"` : ""} yet. `
            : datasetId
              ? `No questions about "${names.get(datasetId)}" yet. `
              : "No questions yet. "}
          <Link href={datasetId ? `/ask?dataset=${datasetId}` : "/ask"} className="font-medium text-accent hover:underline">
            Ask one
          </Link>
          .
        </Card>
      )}
      <div className="space-y-3">
        {data?.map((log) => {
          const s = STATUS[log.status] ?? STATUS.failed;
          return (
            <Card key={log.id} className="space-y-3">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div className="min-w-0">
                  {log.context && <p className="mb-0.5 text-xs text-text-muted">Follow-up to: {log.context}</p>}
                  <p className="font-medium">{log.question}</p>
                  <div className="mt-1 flex flex-wrap items-center gap-2 text-xs text-text-muted">
                    <Badge tone={s.tone}>{s.label}</Badge>
                    {(log.dataset_ids ?? [])
                      .filter((id) => names.has(id))
                      .map((id) => (
                        <Badge key={id} tone="neutral">
                          <Database className="size-3" aria-hidden /> {names.get(id)}
                        </Badge>
                      ))}
                    <span>{formatDate(log.created_at)}</span>
                    <span>·</span>
                    <span>{formatDuration(log.duration_ms)}</span>
                    {log.row_count !== null && (
                      <>
                        <span>·</span>
                        <span>{formatNumber(log.row_count)} rows</span>
                      </>
                    )}
                    {log.attempts > 1 && (
                      <>
                        <span>·</span>
                        <span>{log.attempts} attempts</span>
                      </>
                    )}
                  </div>
                </div>
                <div className="flex flex-wrap items-start gap-2">
                  {log.status === "success" && !!log.row_count && <ExportMenu path={`/export/answer/${log.id}`} compact />}
                  <Link
                    href={`/ask?q=${encodeURIComponent(log.context ? `${log.context} → ${log.question}` : log.question)}${
                      log.dataset_ids?.length === 1 && names.has(log.dataset_ids[0]) ? `&dataset=${log.dataset_ids[0]}` : ""
                    }`}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-border px-3 py-1.5 text-sm text-text-secondary hover:text-text"
                  >
                    <RotateCcw className="size-3.5" aria-hidden /> Ask again
                  </Link>
                </div>
              </div>
              {log.explanation && (
                <p lang={log.language ?? undefined} className="text-sm text-text-secondary">
                  {log.explanation}
                </p>
              )}
              {log.error && log.status !== "success" && <p className="text-sm text-text-secondary">{log.error}</p>}
              {log.sql && <SqlBlock sql={log.sql} />}
              {log.status !== "off_topic" && (
                <AnswerFeedback key={log.id} logId={log.id} initial={log.feedback} initialNote={log.feedback_note} compact />
              )}
            </Card>
          );
        })}
      </div>
    </>
  );
}
