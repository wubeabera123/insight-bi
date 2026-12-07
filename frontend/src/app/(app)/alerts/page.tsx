"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bell, BellRing, Pause, Pencil, Play, Plus, RefreshCw, Trash2 } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { Select, timezones } from "@/components/select-field";
import { Alert, Badge, Button, Card, Field, PageHeader, Spinner } from "@/components/ui";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { formatDate, formatNumber } from "@/lib/format";
import type { AlertCondition, AlertInput, AlertRule, DashboardTile, Recipient, TileNumber } from "@/lib/types";

const CONDITIONS: { value: AlertCondition; label: string; percent: boolean }[] = [
  { value: "drops_by", label: "drops by at least", percent: true },
  { value: "rises_by", label: "rises by at least", percent: true },
  { value: "below", label: "goes below", percent: false },
  { value: "above", label: "goes above", percent: false },
];

const label = (column: string) => column.replace(/_/g, " ").replace(/^\w/, (c) => c.toUpperCase());

function AlertForm({
  initial,
  editingId,
  tiles,
  members,
  onDone,
}: {
  initial: AlertInput;
  editingId: string | null;
  tiles: DashboardTile[];
  members: Recipient[];
  onDone: () => void;
}) {
  const queryClient = useQueryClient();
  const [form, setForm] = useState(initial);
  const [threshold, setThreshold] = useState(String(initial.threshold));
  const set = <K extends keyof AlertInput>(key: K, value: AlertInput[K]) => setForm((f) => ({ ...f, [key]: value }));
  const percent = CONDITIONS.find((c) => c.value === form.condition)?.percent ?? false;

  // The numbers the chosen tile offers, with their current values, so the limit can be set sensibly.
  const numbers = useQuery({
    queryKey: ["tile-numbers", form.tile_id],
    queryFn: () => api<TileNumber[]>(`/alerts/tiles/${form.tile_id}/numbers`),
    enabled: !!form.tile_id,
    retry: 0,
  });
  const watched = numbers.data?.find((n) => n.column === form.column) ?? numbers.data?.[0];

  const save = useMutation({
    mutationFn: () => {
      const body = { ...form, threshold: Number(threshold), column: form.column ?? watched?.column ?? null };
      return editingId
        ? api<AlertRule>(`/alerts/${editingId}`, { method: "PUT", json: body })
        : api<AlertRule>("/alerts", { json: body });
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["alerts"] });
      onDone();
    },
  });
  const validThreshold = threshold.trim() !== "" && Number.isFinite(Number(threshold)) && (!percent || Number(threshold) > 0);

  return (
    <Card className="mb-6">
      <h2 className="mb-4 font-medium">{editingId ? "Edit alert" : "New alert"}</h2>
      <form
        className="space-y-5"
        onSubmit={(e) => {
          e.preventDefault();
          save.mutate();
        }}
      >
        <Field label="Name" placeholder="e.g. Daily revenue drop" value={form.name} maxLength={200}
          onChange={(e) => set("name", e.target.value)} required />

        <div className="grid gap-3 sm:grid-cols-2">
          <Select label="Watch this dashboard tile" value={form.tile_id}
            onChange={(v) => setForm((f) => ({ ...f, tile_id: v, column: null }))}>
            <option value="" disabled>Choose a tile…</option>
            {tiles.map((t) => <option key={t.id} value={t.id}>{t.title}</option>)}
          </Select>
          {numbers.data && numbers.data.length > 1 ? (
            <Select label="Number" value={watched?.column ?? ""} onChange={(v) => set("column", v)}>
              {numbers.data.map((n) => (
                <option key={n.column} value={n.column}>{label(n.column)} (now {formatNumber(n.value)})</option>
              ))}
            </Select>
          ) : (
            <div className="space-y-1.5 text-sm">
              <span className="font-medium">Number</span>
              <p className="py-2 text-text-secondary">
                {!form.tile_id && "Choose a tile first."}
                {numbers.isLoading && "Reading the tile…"}
                {watched && <>{label(watched.column)}: now <strong className="text-text">{formatNumber(watched.value)}</strong></>}
                {numbers.data?.length === 0 && <span className="text-danger">This tile has no number to watch.</span>}
              </p>
            </div>
          )}
        </div>
        {numbers.isError && <Alert>{numbers.error.message}</Alert>}
        {numbers.data && numbers.data.length > 0 && tiles.find((t) => t.id === form.tile_id) && (
          <p className="-mt-3 text-xs text-text-muted">The first row of the tile is watched, e.g. a tile like &quot;Revenue yesterday&quot;.</p>
        )}

        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <Select label="Alert when it" value={form.condition} onChange={(v) => set("condition", v as AlertCondition)}>
            {CONDITIONS.map((c) => <option key={c.value} value={c.value}>{c.label}</option>)}
          </Select>
          <Field label={percent ? "Percent (%)" : "Limit"} type="number" step="any" min={percent ? 0.1 : undefined}
            value={threshold} onChange={(e) => setThreshold(e.target.value)} required
            hint={percent ? "Compared with the previous check" : undefined} />
          <Select label="Check" value={form.frequency} onChange={(v) => set("frequency", v as AlertInput["frequency"])}>
            <option value="daily">Every day</option>
            <option value="hourly">Every hour</option>
          </Select>
          {form.frequency === "daily" && (
            <Select label="At" value={form.hour ?? 8} onChange={(v) => set("hour", Number(v))}>
              {Array.from({ length: 24 }, (_, h) => <option key={h} value={h}>{String(h).padStart(2, "0")}:00</option>)}
            </Select>
          )}
          {form.frequency === "daily" && (
            <Select label="Time zone" value={form.timezone} onChange={(v) => set("timezone", v)}>
              {timezones().map((tz) => <option key={tz} value={tz}>{tz}</option>)}
            </Select>
          )}
        </div>

        <fieldset>
          <legend className="text-sm font-medium">Email</legend>
          <p className="mt-1 mb-2 text-xs text-text-muted">Members of your organization. Each email has an unsubscribe link.</p>
          <div className="grid gap-1 sm:grid-cols-2">
            {members.map((m) => (
              <label key={m.id} className="flex cursor-pointer items-center gap-2 text-sm">
                <input type="checkbox" checked={form.recipient_ids.includes(m.id)}
                  onChange={() => set("recipient_ids", form.recipient_ids.includes(m.id)
                    ? form.recipient_ids.filter((x) => x !== m.id) : [...form.recipient_ids, m.id])} />
                <span className="truncate">{m.full_name} <span className="text-text-muted">({m.email})</span></span>
              </label>
            ))}
          </div>
        </fieldset>

        <div className="flex flex-wrap items-center gap-2">
          <Button type="submit" loading={save.isPending}
            disabled={!form.name.trim() || !form.tile_id || !watched || !validThreshold || form.recipient_ids.length === 0}>
            {editingId ? "Save changes" : "Create alert"}
          </Button>
          <Button type="button" variant="ghost" onClick={onDone}>Cancel</Button>
        </div>
        {save.isError && <Alert>{save.error.message}</Alert>}
      </form>
    </Card>
  );
}

function AlertCard({ alert, onEdit }: { alert: AlertRule; onEdit: () => void }) {
  const queryClient = useQueryClient();
  const refresh = () => queryClient.invalidateQueries({ queryKey: ["alerts"] });
  const check = useMutation({
    mutationFn: () => api<{ value: number | null; fired: boolean; message: string | null; error: string | null }>(
      `/alerts/${alert.id}/check`, { method: "POST" }),
    onSuccess: refresh,
  });
  const toggle = useMutation({
    mutationFn: () => api<AlertRule>(`/alerts/${alert.id}`, {
      method: "PUT",
      json: { ...alert, recipient_ids: alert.recipients.map((r) => r.id), enabled: !alert.enabled },
    }),
    onSuccess: refresh,
  });
  const remove = useMutation({ mutationFn: () => api(`/alerts/${alert.id}`, { method: "DELETE" }), onSuccess: refresh });
  const error = check.error ?? toggle.error ?? remove.error;

  const status = !alert.enabled
    ? <Badge tone="neutral">Paused</Badge>
    : alert.last_error
      ? <Badge tone="danger">Problem</Badge>
      : alert.triggered
        ? <Badge tone="warning"><BellRing className="size-3" aria-hidden /> Firing</Badge>
        : <Badge tone="success">Watching</Badge>;

  return (
    <Card className="space-y-3">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <p className="flex flex-wrap items-center gap-2 font-medium">{alert.name} {status}</p>
          <p className="mt-1 text-sm text-text-secondary">
            When <strong className="text-text">{alert.tile_title}</strong>
            {alert.column && ` · ${label(alert.column)}`} {alert.rule}
          </p>
          <p className="mt-1 text-xs text-text-muted">
            {alert.schedule} · To: {alert.recipients.length ? alert.recipients.map((r) => r.full_name || r.email).join(", ") : "nobody"}
          </p>
          <p className="mt-1 text-xs text-text-muted">
            {[
              alert.last_value !== null && `Last value: ${formatNumber(alert.last_value)}`,
              alert.last_checked_at && `checked ${formatDate(alert.last_checked_at)}`,
              alert.enabled && alert.next_check_at && `next check ${formatDate(alert.next_check_at)}`,
            ].filter(Boolean).join(" · ")}
          </p>
          {alert.last_error && <p className="mt-1 text-xs text-danger">{alert.last_error}</p>}
        </div>
        <div className="flex flex-wrap gap-2">
          <Button variant="secondary" loading={check.isPending} onClick={() => check.mutate()}>
            {!check.isPending && <RefreshCw className="size-4" aria-hidden />} Check now
          </Button>
          <Button variant="ghost" aria-label={alert.enabled ? `Pause ${alert.name}` : `Resume ${alert.name}`}
            title={alert.enabled ? "Pause" : "Resume"} loading={toggle.isPending} onClick={() => toggle.mutate()}>
            {!toggle.isPending && (alert.enabled ? <Pause className="size-4" aria-hidden /> : <Play className="size-4" aria-hidden />)}
          </Button>
          <Button variant="ghost" aria-label={`Edit ${alert.name}`} title="Edit" onClick={onEdit}>
            <Pencil className="size-4" aria-hidden />
          </Button>
          <Button variant="ghost" aria-label={`Delete ${alert.name}`} title="Delete" loading={remove.isPending}
            onClick={() => confirm(`Delete the alert "${alert.name}"?`) && remove.mutate()}>
            <Trash2 className="size-4" aria-hidden />
          </Button>
        </div>
      </div>
      {check.data && (
        <p className={`text-sm ${check.data.fired ? "text-warning" : check.data.error ? "text-danger" : "text-success"}`}>
          {check.data.error ?? (check.data.fired
            ? `Fired: ${check.data.message} Emails sent.`
            : `Checked: ${formatNumber(check.data.value ?? 0)}, no alert.`)}
        </p>
      )}
      {error && <p className="text-sm text-danger">{error.message}</p>}
      {alert.events.length > 0 && (
        <div className="border-t border-border pt-3">
          <p className="mb-1.5 text-xs font-medium text-text-secondary">Recent alerts</p>
          <ul className="space-y-1 text-sm">
            {alert.events.map((e) => (
              <li key={e.created_at} className="flex flex-wrap gap-x-2">
                <span className="whitespace-nowrap text-xs text-text-muted">{formatDate(e.created_at)}</span>
                <span>{e.message}</span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </Card>
  );
}

const blank = (tileId = ""): AlertInput => ({
  name: "",
  tile_id: tileId,
  column: null,
  condition: "drops_by",
  threshold: 20,
  frequency: "daily",
  hour: 8,
  timezone: "Africa/Addis_Ababa",
  recipient_ids: [],
  enabled: true,
});

export default function AlertsPage() {
  const { currentOrg } = useAuth();
  const canManage = currentOrg?.role === "owner" || currentOrg?.role === "admin";
  const [editing, setEditing] = useState<{ id: string | null; initial: AlertInput } | null>(null);

  const alerts = useQuery({ queryKey: ["alerts"], queryFn: () => api<AlertRule[]>("/alerts"), enabled: canManage });
  const tiles = useQuery({ queryKey: ["dashboard-tiles"], queryFn: () => api<DashboardTile[]>("/dashboard/tiles"), enabled: canManage });
  const members = useQuery({ queryKey: ["report-recipients"], queryFn: () => api<Recipient[]>("/reports/recipients"), enabled: canManage });
  const noTiles = tiles.data && tiles.data.length === 0;

  const header = (
    <PageHeader
      title="Alerts"
      description="Get an email when a dashboard number crosses a limit or changes sharply. Checks re-run the tile's saved query (no AI cost)."
      actions={canManage && !editing && !noTiles ? (
        <Button onClick={() => setEditing({ id: null, initial: blank(tiles.data?.[0]?.id) })}>
          <Plus className="size-4" aria-hidden /> New alert
        </Button>
      ) : undefined}
    />
  );

  if (!canManage) {
    return (
      <>
        {header}
        <Alert kind="info">Only owners and admins can set up alerts. Ask one of them to add you to an alert.</Alert>
      </>
    );
  }

  return (
    <>
      {header}
      {noTiles && (
        <div className="mb-6">
          <Alert kind="info">
            Alerts watch numbers on your dashboard. Ask a question such as &quot;What was total revenue yesterday?&quot;, then use{" "}
            <strong>Save to dashboard</strong>. <Link href="/ask" className="font-medium underline">Ask a question</Link>
          </Alert>
        </div>
      )}
      {editing && tiles.data && members.data && (
        <AlertForm key={editing.id ?? "new"} initial={editing.initial} editingId={editing.id}
          tiles={tiles.data} members={members.data} onDone={() => setEditing(null)} />
      )}
      {alerts.isLoading && <Spinner label="Loading alerts…" />}
      {alerts.error && <Alert>{alerts.error.message}</Alert>}
      {alerts.data && alerts.data.length === 0 && !editing && !noTiles && (
        <Card className="text-center text-sm text-text-secondary">
          <Bell className="mx-auto mb-2 size-6 text-text-muted" aria-hidden />
          No alerts yet. For example: email me when yesterday&apos;s revenue drops by 20% or more.
        </Card>
      )}
      <div className="space-y-3">
        {alerts.data?.map((a) => (
          <AlertCard key={a.id} alert={a} onEdit={() => setEditing({
            id: a.id,
            initial: {
              name: a.name, tile_id: a.tile_id, column: a.column, condition: a.condition, threshold: a.threshold,
              frequency: a.frequency, hour: a.hour ?? 8, timezone: a.timezone,
              recipient_ids: a.recipients.map((r) => r.id), enabled: a.enabled,
            },
          })} />
        ))}
      </div>
    </>
  );
}
