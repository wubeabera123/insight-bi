"use client";

import { useQuery } from "@tanstack/react-query";
import { RotateCcw } from "lucide-react";
import Link from "next/link";

import { SqlBlock } from "@/components/sql-block";
import { Alert, Badge, Card, PageHeader, Spinner } from "@/components/ui";
import { api } from "@/lib/api";
import { formatDate, formatDuration, formatNumber } from "@/lib/format";
import type { AskStatus, QueryLog } from "@/lib/types";

const STATUS: Record<AskStatus, { label: string; tone: "success" | "danger" | "warning" | "accent" | "neutral" }> = {
  success: { label: "Answered", tone: "success" },
  failed: { label: "Failed", tone: "danger" },
  cannot_answer: { label: "Not answerable", tone: "warning" },
  about_data: { label: "About your data", tone: "accent" },
  off_topic: { label: "Off topic", tone: "neutral" },
};

export default function HistoryPage() {
  const { data, isLoading, error } = useQuery({
    queryKey: ["history"],
    queryFn: () => api<QueryLog[]>("/ask/history?limit=50"),
  });

  return (
    <>
      <PageHeader title="History" description="Recent questions asked in your organization." />
      {isLoading && <Spinner label="Loading history…" />}
      {error && <Alert>{error.message}</Alert>}
      {data && data.length === 0 && (
        <Card className="text-center text-sm text-text-secondary">
          No questions yet. <Link href="/ask" className="font-medium text-accent hover:underline">Ask your first one</Link>.
        </Card>
      )}
      <div className="space-y-3">
        {data?.map((log) => {
          const s = STATUS[log.status] ?? STATUS.failed;
          return (
            <Card key={log.id} className="space-y-3">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div className="min-w-0">
                  <p className="font-medium">{log.question}</p>
                  <div className="mt-1 flex flex-wrap items-center gap-2 text-xs text-text-muted">
                    <Badge tone={s.tone}>{s.label}</Badge>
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
                <Link
                  href={`/ask?q=${encodeURIComponent(log.question)}`}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-border px-3 py-1.5 text-sm text-text-secondary hover:text-text"
                >
                  <RotateCcw className="size-3.5" aria-hidden /> Ask again
                </Link>
              </div>
              {log.explanation && <p className="text-sm text-text-secondary">{log.explanation}</p>}
              {log.error && log.status !== "success" && <p className="text-sm text-text-secondary">{log.error}</p>}
              {log.sql && <SqlBlock sql={log.sql} />}
            </Card>
          );
        })}
      </div>
    </>
  );
}
