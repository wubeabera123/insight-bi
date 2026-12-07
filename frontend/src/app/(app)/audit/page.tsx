"use client";

import { useInfiniteQuery, useMutation, useQuery } from "@tanstack/react-query";
import { Download, ScrollText } from "lucide-react";
import { useState } from "react";

import { Alert, Badge, Button, Card, PageHeader, Spinner } from "@/components/ui";
import { api, download } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { formatDate, humanize } from "@/lib/format";
import type { AuditCategory, AuditEvent, TeamMember } from "@/lib/types";

const PAGE = 50;

const CATEGORY_LABELS: Record<string, string> = {
  alert: "Alerts", connection: "Connections", dataset: "Datasets", export: "Exports", glossary: "Glossary",
  member: "Team", report: "Reports", tile: "Dashboard",
};

const selectClass = "rounded-lg border border-border bg-surface px-3 py-2 text-sm outline-none focus:border-accent";

/** "from -> to" changes and other details, e.g. "rows: 11,044 · file: sales.csv". */
function Details({ event }: { event: AuditEvent }) {
  const { from, to, ...rest } = event.details;
  const entries = Object.entries(rest).filter(([, v]) => v !== null && v !== "");
  if (from === undefined && entries.length === 0) return null;
  return (
    <p className="mt-0.5 text-xs break-words text-text-muted">
      {from !== undefined && <span>{String(from)} → {String(to)}{entries.length > 0 && " · "}</span>}
      {entries.map(([k, v]) => `${humanize(k)}: ${typeof v === "number" ? v.toLocaleString("en-US") : String(v)}`).join(" · ")}
    </p>
  );
}

export default function AuditPage() {
  const { currentOrg } = useAuth();
  const canView = currentOrg?.role === "owner" || currentOrg?.role === "admin";
  const [category, setCategory] = useState("");
  const [actor, setActor] = useState("");

  const filters = new URLSearchParams();
  if (category) filters.set("category", category);
  if (actor) filters.set("actor_id", actor);

  const categories = useQuery({
    queryKey: ["audit", "categories"],
    queryFn: () => api<AuditCategory[]>("/audit/categories"),
    enabled: canView,
  });
  const members = useQuery({ queryKey: ["team"], queryFn: () => api<TeamMember[]>("/team/members"), enabled: canView });
  const events = useInfiniteQuery({
    queryKey: ["audit", category, actor],
    queryFn: ({ pageParam }) => {
      const params = new URLSearchParams(filters);
      params.set("limit", String(PAGE));
      if (pageParam) {
        params.set("before", pageParam.created_at);
        params.set("before_id", pageParam.id);
      }
      return api<AuditEvent[]>(`/audit?${params}`);
    },
    initialPageParam: null as AuditEvent | null,
    getNextPageParam: (last) => (last.length === PAGE ? last[last.length - 1] : undefined),
    enabled: canView,
  });
  const exportCsv = useMutation({ mutationFn: () => download(`/audit/export?${filters}`, "audit-log.csv") });

  if (!canView) {
    return (
      <>
        <PageHeader title="Audit log" />
        <Alert kind="info">Only owners and admins can see the audit log.</Alert>
      </>
    );
  }

  const rows = events.data?.pages.flat() ?? [];

  return (
    <>
      <PageHeader
        title="Audit log"
        description="Every change in your organization: who did it, when and from where. Entries can't be edited or deleted."
        actions={
          <Button variant="secondary" loading={exportCsv.isPending} onClick={() => exportCsv.mutate()}>
            {!exportCsv.isPending && <Download className="size-4" aria-hidden />} Export CSV
          </Button>
        }
      />
      {exportCsv.isError && <div className="mb-3"><Alert>{exportCsv.error.message}</Alert></div>}

      <div className="mb-4 flex flex-wrap gap-3">
        <label className="flex items-center gap-2 text-sm">
          <span className="text-text-secondary">Area</span>
          <select value={category} onChange={(e) => setCategory(e.target.value)} className={selectClass}>
            <option value="">Everything</option>
            {categories.data
              ?.map((c) => ({ value: c.category, label: CATEGORY_LABELS[c.category] ?? humanize(c.category) }))
              .sort((a, b) => a.label.localeCompare(b.label))
              .map((c) => <option key={c.value} value={c.value}>{c.label}</option>)}
          </select>
        </label>
        <label className="flex items-center gap-2 text-sm">
          <span className="text-text-secondary">Person</span>
          <select value={actor} onChange={(e) => setActor(e.target.value)} className={selectClass}>
            <option value="">Everyone</option>
            {members.data?.map((m) => <option key={m.user_id} value={m.user_id}>{m.full_name}</option>)}
          </select>
        </label>
      </div>

      {events.isLoading && <Spinner label="Loading audit log…" />}
      {events.error && <Alert>{events.error.message}</Alert>}

      {events.isSuccess && rows.length === 0 && (
        <Card className="text-center">
          <ScrollText className="mx-auto size-8 text-text-muted" aria-hidden />
          <p className="mt-2 font-medium">Nothing recorded {category || actor ? "for these filters" : "yet"}</p>
          <p className="mt-1 text-sm text-text-secondary">Changes to datasets, reports, alerts, the team and more appear here.</p>
        </Card>
      )}

      {rows.length > 0 && (
        <div className="overflow-x-auto rounded-xl border border-border bg-surface">
          <table className="w-full text-sm">
            <thead className="bg-background text-left text-text-secondary">
              <tr>
                <th scope="col" className="px-4 py-2.5 font-medium">When</th>
                <th scope="col" className="px-4 py-2.5 font-medium">Who</th>
                <th scope="col" className="px-4 py-2.5 font-medium">What</th>
                <th scope="col" className="px-4 py-2.5 font-medium">From</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((e) => (
                <tr key={e.id} className="border-t border-border align-top">
                  <td className="px-4 py-3 whitespace-nowrap text-text-secondary">{formatDate(e.created_at)}</td>
                  <td className="px-4 py-3">
                    <p className="font-medium">{e.actor_name.replace(/ <.*>$/, "")}</p>
                    <p className="text-xs text-text-muted">{/<(.*)>$/.exec(e.actor_name)?.[1]}</p>
                  </td>
                  <td className="px-4 py-3">
                    <Badge tone={e.action.endsWith("deleted") || e.action.endsWith("removed") ? "danger" : "neutral"}>
                      {CATEGORY_LABELS[e.action.split(".")[0]] ?? e.action.split(".")[0]}
                    </Badge>{" "}
                    {e.description.replace(/ \(.* -> .*\)$/, "")}
                    <Details event={e} />
                  </td>
                  <td className="px-4 py-3 font-mono text-xs whitespace-nowrap text-text-muted">{e.ip_address ?? "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {events.hasNextPage && (
        <div className="mt-4 text-center">
          <Button variant="secondary" loading={events.isFetchingNextPage} onClick={() => events.fetchNextPage()}>
            Load older events
          </Button>
        </div>
      )}
    </>
  );
}
