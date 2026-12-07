"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Mail, Pause, Pencil, Play, Plus, Send, Trash2 } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { Alert, Badge, Button, Card, Field, PageHeader, Spinner } from "@/components/ui";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { formatDate } from "@/lib/format";
import type { DashboardTile, Frequency, Recipient, Report, ReportInput } from "@/lib/types";

const WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];

function timezones(): string[] {
  const browser = typeof Intl !== "undefined" ? Intl.DateTimeFormat().resolvedOptions().timeZone : "";
  return [...new Set(["Africa/Addis_Ababa", browser, "Africa/Nairobi", "UTC", "Europe/London", "America/New_York"].filter(Boolean))];
}

const blank = (): ReportInput => ({
  name: "",
  frequency: "weekly",
  hour: 8,
  weekday: 0,
  day_of_month: 1,
  timezone: "Africa/Addis_Ababa",
  tile_ids: [],
  recipient_ids: [],
  enabled: true,
});

const selectClass =
  "w-full rounded-lg border border-border bg-surface px-3 py-2 text-sm outline-none focus:border-accent";

function Select({ label, value, onChange, children }: {
  label: string;
  value: string | number;
  onChange: (value: string) => void;
  children: React.ReactNode;
}) {
  return (
    <label className="block space-y-1.5">
      <span className="text-sm font-medium">{label}</span>
      <select value={value} onChange={(e) => onChange(e.target.value)} className={selectClass}>
        {children}
      </select>
    </label>
  );
}

function ReportForm({
  initial,
  editingId,
  tiles,
  members,
  onDone,
}: {
  initial: ReportInput;
  editingId: string | null;
  tiles: DashboardTile[];
  members: Recipient[];
  onDone: () => void;
}) {
  const queryClient = useQueryClient();
  const [form, setForm] = useState(initial);
  const set = <K extends keyof ReportInput>(key: K, value: ReportInput[K]) => setForm((f) => ({ ...f, [key]: value }));
  const toggle = (key: "tile_ids" | "recipient_ids", id: string) =>
    setForm((f) => ({ ...f, [key]: f[key].includes(id) ? f[key].filter((x) => x !== id) : [...f[key], id] }));

  const save = useMutation({
    mutationFn: () =>
      editingId
        ? api<Report>(`/reports/${editingId}`, { method: "PUT", json: form })
        : api<Report>("/reports", { json: form }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["reports"] });
      onDone();
    },
  });

  return (
    <Card className="mb-6">
      <h2 className="mb-4 font-medium">{editingId ? "Edit report" : "New scheduled report"}</h2>
      <form
        className="space-y-5"
        onSubmit={(e) => {
          e.preventDefault();
          save.mutate();
        }}
      >
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <div className="sm:col-span-2 lg:col-span-4">
            <Field label="Name" placeholder="e.g. Weekly sales summary" value={form.name} maxLength={200}
              onChange={(e) => set("name", e.target.value)} required />
          </div>
          <Select label="How often" value={form.frequency} onChange={(v) => set("frequency", v as Frequency)}>
            <option value="daily">Every day</option>
            <option value="weekly">Every week</option>
            <option value="monthly">Every month</option>
          </Select>
          {form.frequency === "weekly" && (
            <Select label="On" value={form.weekday ?? 0} onChange={(v) => set("weekday", Number(v))}>
              {WEEKDAYS.map((d, i) => <option key={d} value={i}>{d}</option>)}
            </Select>
          )}
          {form.frequency === "monthly" && (
            <Select label="On day" value={form.day_of_month ?? 1} onChange={(v) => set("day_of_month", Number(v))}>
              {Array.from({ length: 28 }, (_, i) => <option key={i + 1} value={i + 1}>{i + 1}</option>)}
            </Select>
          )}
          <Select label="At" value={form.hour} onChange={(v) => set("hour", Number(v))}>
            {Array.from({ length: 24 }, (_, h) => <option key={h} value={h}>{String(h).padStart(2, "0")}:00</option>)}
          </Select>
          <Select label="Time zone" value={form.timezone} onChange={(v) => set("timezone", v)}>
            {timezones().map((tz) => <option key={tz} value={tz}>{tz}</option>)}
          </Select>
        </div>

        <fieldset>
          <legend className="text-sm font-medium">Dashboard tiles to include</legend>
          {tiles.length === 0 ? (
            <p className="mt-1 text-sm text-text-secondary">
              Your dashboard is empty. Ask a question and use <strong className="text-text">Save to dashboard</strong> first:
              reports email dashboard tiles. <Link href="/ask" className="font-medium text-accent hover:underline">Ask a question</Link>
            </p>
          ) : (
            <>
              <p className="mt-1 mb-2 text-xs text-text-muted">None ticked = every tile, including ones added later.</p>
              <div className="grid gap-1 sm:grid-cols-2">
                {tiles.map((t) => (
                  <label key={t.id} className="flex cursor-pointer items-center gap-2 text-sm">
                    <input type="checkbox" checked={form.tile_ids.includes(t.id)} onChange={() => toggle("tile_ids", t.id)} />
                    <span className="truncate">{t.title}</span>
                  </label>
                ))}
              </div>
            </>
          )}
        </fieldset>

        <fieldset>
          <legend className="text-sm font-medium">Send to</legend>
          <p className="mt-1 mb-2 text-xs text-text-muted">Members of your organization. Each email has an unsubscribe link.</p>
          <div className="grid gap-1 sm:grid-cols-2">
            {members.map((m) => (
              <label key={m.id} className="flex cursor-pointer items-center gap-2 text-sm">
                <input type="checkbox" checked={form.recipient_ids.includes(m.id)} onChange={() => toggle("recipient_ids", m.id)} />
                <span className="truncate">{m.full_name} <span className="text-text-muted">({m.email})</span></span>
              </label>
            ))}
          </div>
        </fieldset>

        <div className="flex flex-wrap items-center gap-2">
          <Button type="submit" loading={save.isPending} disabled={!form.name.trim() || form.recipient_ids.length === 0 || tiles.length === 0}>
            {editingId ? "Save changes" : "Schedule report"}
          </Button>
          <Button type="button" variant="ghost" onClick={onDone}>Cancel</Button>
        </div>
        {save.isError && <Alert>{save.error.message}</Alert>}
      </form>
    </Card>
  );
}

function ReportRow({ report, onEdit }: { report: Report; onEdit: () => void }) {
  const queryClient = useQueryClient();
  const refresh = () => queryClient.invalidateQueries({ queryKey: ["reports"] });
  const send = useMutation({
    mutationFn: () => api<{ sent: number; errors: string[] }>(`/reports/${report.id}/send`, { method: "POST" }),
    onSuccess: refresh,
  });
  const toggle = useMutation({
    mutationFn: () =>
      api<Report>(`/reports/${report.id}`, {
        method: "PUT",
        json: { ...report, recipient_ids: report.recipients.map((r) => r.id), enabled: !report.enabled },
      }),
    onSuccess: refresh,
  });
  const remove = useMutation({
    mutationFn: () => api(`/reports/${report.id}`, { method: "DELETE" }),
    onSuccess: refresh,
  });
  const error = send.error ?? toggle.error ?? remove.error;

  return (
    <Card className="space-y-3">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <p className="flex flex-wrap items-center gap-2 font-medium">
            {report.name}
            {report.enabled ? <Badge tone="success">Active</Badge> : <Badge tone="neutral">Paused</Badge>}
          </p>
          <p className="mt-1 text-sm text-text-secondary">
            {report.schedule} · {report.tile_ids.length ? `${report.tile_ids.length} tile${report.tile_ids.length > 1 ? "s" : ""}` : "all tiles"}
          </p>
          <p className="mt-1 text-xs text-text-muted">
            To: {report.recipients.length ? report.recipients.map((r) => r.full_name || r.email).join(", ") : "nobody (everyone unsubscribed or left)"}
          </p>
          <p className="mt-1 text-xs text-text-muted">
            {report.enabled && report.next_run_at && `Next: ${formatDate(report.next_run_at)}`}
            {report.last_sent_at && ` · Last sent: ${formatDate(report.last_sent_at)}`}
          </p>
          {report.last_error && <p className="mt-1 text-xs text-danger">{report.last_error}</p>}
        </div>
        <div className="flex flex-wrap gap-2">
          <Button variant="secondary" loading={send.isPending} disabled={report.recipients.length === 0} onClick={() => send.mutate()}>
            {!send.isPending && <Send className="size-4" aria-hidden />} Send now
          </Button>
          <Button variant="ghost" aria-label={report.enabled ? `Pause ${report.name}` : `Resume ${report.name}`}
            title={report.enabled ? "Pause" : "Resume"} loading={toggle.isPending} onClick={() => toggle.mutate()}>
            {!toggle.isPending && (report.enabled ? <Pause className="size-4" aria-hidden /> : <Play className="size-4" aria-hidden />)}
          </Button>
          <Button variant="ghost" aria-label={`Edit ${report.name}`} title="Edit" onClick={onEdit}>
            <Pencil className="size-4" aria-hidden />
          </Button>
          <Button variant="ghost" aria-label={`Delete ${report.name}`} title="Delete" loading={remove.isPending}
            onClick={() => confirm(`Delete the report "${report.name}"? No more emails will be sent.`) && remove.mutate()}>
            <Trash2 className="size-4" aria-hidden />
          </Button>
        </div>
      </div>
      {send.data && (
        <p className="text-sm text-success">
          Sent to {send.data.sent} {send.data.sent === 1 ? "person" : "people"}.
          {send.data.errors.length > 0 && <span className="text-danger"> {send.data.errors.join("; ")}</span>}
        </p>
      )}
      {error && <p className="text-sm text-danger">{error.message}</p>}
    </Card>
  );
}

export default function ReportsPage() {
  const { currentOrg } = useAuth();
  const canManage = currentOrg?.role === "owner" || currentOrg?.role === "admin";
  const [editing, setEditing] = useState<{ id: string | null; initial: ReportInput } | null>(null);

  const reports = useQuery({ queryKey: ["reports"], queryFn: () => api<Report[]>("/reports"), enabled: canManage });
  const tiles = useQuery({ queryKey: ["dashboard-tiles"], queryFn: () => api<DashboardTile[]>("/dashboard/tiles"), enabled: canManage });
  const members = useQuery({ queryKey: ["report-recipients"], queryFn: () => api<Recipient[]>("/reports/recipients"), enabled: canManage });

  const header = (
    <PageHeader
      title="Scheduled reports"
      description="Email dashboard tiles on a schedule. Numbers are re-calculated from the latest data each time (no AI cost)."
      actions={
        canManage && !editing ? (
          <Button onClick={() => setEditing({ id: null, initial: blank() })}>
            <Plus className="size-4" aria-hidden /> New report
          </Button>
        ) : undefined
      }
    />
  );

  if (!canManage) {
    return (
      <>
        {header}
        <Alert kind="info">Only owners and admins can schedule reports. Ask one of them to add you to a report.</Alert>
      </>
    );
  }

  return (
    <>
      {header}
      {editing && tiles.data && members.data && (
        <ReportForm
          key={editing.id ?? "new"}
          initial={editing.initial}
          editingId={editing.id}
          tiles={tiles.data}
          members={members.data}
          onDone={() => setEditing(null)}
        />
      )}
      {reports.isLoading && <Spinner label="Loading reports…" />}
      {reports.error && <Alert>{reports.error.message}</Alert>}
      {reports.data && reports.data.length === 0 && !editing && (
        <Card className="text-center text-sm text-text-secondary">
          <Mail className="mx-auto mb-2 size-6 text-text-muted" aria-hidden />
          No scheduled reports yet. Create one to get your dashboard by email every day, week or month.
        </Card>
      )}
      <div className="space-y-3">
        {reports.data?.map((r) => (
          <ReportRow
            key={r.id}
            report={r}
            onEdit={() =>
              setEditing({
                id: r.id,
                initial: {
                  name: r.name,
                  frequency: r.frequency,
                  hour: r.hour,
                  weekday: r.weekday ?? 0,
                  day_of_month: r.day_of_month ?? 1,
                  timezone: r.timezone,
                  tile_ids: r.tile_ids,
                  recipient_ids: r.recipients.map((x) => x.id),
                  enabled: r.enabled,
                },
              })
            }
          />
        ))}
      </div>
    </>
  );
}
