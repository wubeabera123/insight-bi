"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CircleCheck, DatabaseZap, Plug, RefreshCw, Trash2 } from "lucide-react";
import { useState } from "react";

import { Alert, Button, Card, Field } from "@/components/ui";
import { api } from "@/lib/api";
import { formatDate, formatNumber } from "@/lib/format";
import type { Dataset, DbConnection, DbKind, SourceTable } from "@/lib/types";

/** Each database: its default port and the SSL choices it supports (we connect to a checked IP,
 * so only PostgreSQL can also verify the certificate's host name). */
const KINDS: Record<DbKind, { label: string; port: string; ssl: [string, string][]; tip: string }> = {
  postgresql: {
    label: "PostgreSQL",
    port: "5432",
    ssl: [
      ["require", "Required (recommended)"],
      ["verify-full", "Required + verify certificate"],
      ["prefer", "Use if available"],
      ["disable", "Off (local databases only)"],
    ],
    tip: "Use a read-only database user.",
  },
  mysql: {
    label: "MySQL / MariaDB",
    port: "3306",
    ssl: [
      ["require", "Required (recommended)"],
      ["verify-ca", "Required + verify certificate"],
      ["prefer", "Use if available"],
      ["disable", "Off (local databases only)"],
    ],
    tip: "Use a user with SELECT permission only.",
  },
  sqlserver: {
    label: "SQL Server",
    port: "1433",
    ssl: [
      ["require", "Encrypt (recommended)"],
      ["prefer", "Encrypt if available"],
      ["disable", "Off (local databases only)"],
    ],
    tip: "Use a login with read access only (the db_datareader role).",
  },
};

const EMPTY = {
  kind: "postgresql" as DbKind,
  name: "",
  host: "",
  port: "5432",
  database: "",
  username: "",
  password: "",
  ssl_mode: "require",
};

function params(form: typeof EMPTY) {
  return { ...form, port: Number(form.port) || Number(KINDS[form.kind].port) };
}

/** Pick tables of a saved connection and import them as datasets. */
function TablePicker({ connection, onDone }: { connection: DbConnection; onDone: () => void }) {
  const queryClient = useQueryClient();
  const [selected, setSelected] = useState<string[]>([]);
  const tables = useQuery({
    queryKey: ["connection-tables", connection.id],
    queryFn: () => api<SourceTable[]>(`/connections/${connection.id}/tables`),
  });
  const importTables = useMutation({
    mutationFn: () =>
      api<{ datasets: Dataset[]; errors: string[] }>(`/connections/${connection.id}/import`, { json: { tables: selected } }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["datasets"] });
      queryClient.invalidateQueries({ queryKey: ["connections"] });
      setSelected([]);
    },
  });
  const toggle = (q: string) =>
    setSelected((s) => (s.includes(q) ? s.filter((x) => x !== q) : s.length < 10 ? [...s, q] : s));

  return (
    <div className="mt-3 space-y-3 rounded-lg border border-border p-3">
      <p className="text-sm font-medium">Choose tables to import from {connection.name} (up to 10)</p>
      {tables.isLoading && <p className="text-sm text-text-secondary">Reading the database…</p>}
      {tables.isError && <Alert>{tables.error.message}</Alert>}
      {tables.data && tables.data.length === 0 && <p className="text-sm text-text-secondary">No tables found.</p>}
      {tables.data && tables.data.length > 0 && (
        <div className="max-h-64 space-y-1 overflow-auto">
          {tables.data.map((t) => (
            <label key={t.qualified} className="flex cursor-pointer items-center gap-2 rounded px-1 py-0.5 text-sm hover:bg-background">
              <input type="checkbox" checked={selected.includes(t.qualified)} onChange={() => toggle(t.qualified)} />
              <span className="font-mono text-xs">{t.qualified}</span>
              {t.rows_estimate !== null && <span className="text-xs text-text-muted">~{formatNumber(t.rows_estimate)} rows</span>}
            </label>
          ))}
        </div>
      )}
      <div className="flex flex-wrap items-center gap-2">
        <Button disabled={selected.length === 0} loading={importTables.isPending} onClick={() => importTables.mutate()}>
          Import {selected.length > 0 ? `${selected.length} table${selected.length > 1 ? "s" : ""}` : "tables"}
        </Button>
        <Button variant="ghost" onClick={onDone}>Close</Button>
      </div>
      {importTables.isError && <Alert>{importTables.error.message}</Alert>}
      {importTables.data && (
        <div className="space-y-1 text-sm">
          {importTables.data.datasets.map((d) => (
            <p key={d.id} className="flex items-center gap-1.5 text-success">
              <CircleCheck className="size-4" aria-hidden /> Imported {d.name}: {formatNumber(d.row_count)} rows
            </p>
          ))}
          {importTables.data.errors.map((e) => <p key={e} className="text-danger">{e}</p>)}
        </div>
      )}
    </div>
  );
}

function ConnectionRow({ connection }: { connection: DbConnection }) {
  const queryClient = useQueryClient();
  const [picking, setPicking] = useState(false);
  const refresh = () => {
    queryClient.invalidateQueries({ queryKey: ["connections"] });
    queryClient.invalidateQueries({ queryKey: ["datasets"] });
    queryClient.invalidateQueries({ queryKey: ["tile-data"] });
  };
  const sync = useMutation({
    mutationFn: () => api<{ synced: number; errors: string[] }>(`/connections/${connection.id}/sync`, { method: "POST" }),
    onSuccess: refresh,
  });
  const remove = useMutation({
    mutationFn: () => api(`/connections/${connection.id}`, { method: "DELETE" }),
    onSuccess: refresh,
  });

  return (
    <div className="border-t border-border py-3 first:border-t-0">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <p className="font-medium">{connection.name}</p>
          <p className="truncate font-mono text-xs text-text-muted">
            {`${KINDS[connection.kind]?.label ?? connection.kind} · ${connection.username}@${connection.host}:${connection.port}/${connection.database}`}
          </p>
          <p className="mt-1 text-xs text-text-secondary">
            {connection.dataset_count} imported table{connection.dataset_count === 1 ? "" : "s"}
            {connection.last_synced_at && ` · last synced ${formatDate(connection.last_synced_at)}`}
          </p>
          {connection.last_error && <p className="mt-1 text-xs text-danger">{connection.last_error}</p>}
        </div>
        <div className="flex flex-wrap gap-2">
          <Button variant="secondary" onClick={() => setPicking((p) => !p)}>
            <DatabaseZap className="size-4" aria-hidden /> Import tables
          </Button>
          <Button variant="secondary" loading={sync.isPending} disabled={connection.dataset_count === 0} onClick={() => sync.mutate()}>
            {!sync.isPending && <RefreshCw className="size-4" aria-hidden />} Sync now
          </Button>
          <Button
            variant="ghost"
            aria-label={`Delete connection ${connection.name}`}
            loading={remove.isPending}
            onClick={() =>
              confirm(`Delete the connection "${connection.name}"? Its saved password is erased; imported datasets stay as copies.`) &&
              remove.mutate()
            }
          >
            <Trash2 className="size-4" aria-hidden />
          </Button>
        </div>
      </div>
      {sync.data && (
        <p className="mt-2 text-xs text-success">
          Synced {sync.data.synced} table{sync.data.synced === 1 ? "" : "s"}.
          {sync.data.errors.length > 0 && <span className="text-danger"> {sync.data.errors.join("; ")}</span>}
        </p>
      )}
      {(sync.isError || remove.isError) && <p className="mt-2 text-xs text-danger">{(sync.error ?? remove.error)?.message}</p>}
      {picking && <TablePicker connection={connection} onDone={() => setPicking(false)} />}
    </div>
  );
}

/** "Connect a database" section of the Datasets page (owners/admins only). */
export function ConnectionsPanel() {
  const queryClient = useQueryClient();
  const [open, setOpen] = useState(false);
  const [form, setForm] = useState(EMPTY);
  const connections = useQuery({ queryKey: ["connections"], queryFn: () => api<DbConnection[]>("/connections") });
  const set = (key: keyof typeof EMPTY) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) =>
    setForm((f) => ({ ...f, [key]: e.target.value }));

  const test = useMutation({
    mutationFn: () => api<{ ok: boolean; tables: SourceTable[] }>("/connections/test", { json: params(form) }),
  });
  const save = useMutation({
    mutationFn: () => api<DbConnection>("/connections", { json: params(form) }),
    onSuccess: () => {
      setForm(EMPTY);
      setOpen(false);
      test.reset();
      queryClient.invalidateQueries({ queryKey: ["connections"] });
    },
  });
  const filled = form.name && form.host && form.database && form.username && form.password;

  return (
    <Card className="mb-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="flex items-center gap-2 font-medium"><Plug className="size-4" aria-hidden /> Connect a database</h2>
          <p className="mt-1 text-sm text-text-secondary">
            Import tables from your company&apos;s PostgreSQL, MySQL / MariaDB or SQL Server database. They are copied
            into InsightBI and refreshed with <strong className="text-text">Sync now</strong>. Use a read-only database user.
          </p>
        </div>
        {!open && <Button variant="secondary" onClick={() => setOpen(true)}>Add connection</Button>}
      </div>

      {open && (
        <form
          className="mt-4 space-y-3"
          onSubmit={(e) => {
            e.preventDefault();
            save.mutate();
          }}
        >
          <div className="flex flex-wrap items-center gap-2" role="radiogroup" aria-label="Database type">
            {(Object.keys(KINDS) as DbKind[]).map((kind) => (
              <button
                key={kind}
                type="button"
                role="radio"
                aria-checked={form.kind === kind}
                onClick={() => {
                  // new defaults for port and SSL, unless the user already typed a custom port
                  const customPort = !Object.values(KINDS).some((k) => k.port === form.port);
                  setForm((f) => ({ ...f, kind, port: customPort ? f.port : KINDS[kind].port, ssl_mode: "require" }));
                  test.reset();
                }}
                className={`rounded-full border px-3 py-1 text-xs font-medium ${
                  form.kind === kind ? "border-accent bg-accent-soft text-accent" : "border-border text-text-secondary hover:text-text"
                }`}
              >
                {KINDS[kind].label}
              </button>
            ))}
            <span className="text-xs text-text-muted">{KINDS[form.kind].tip}</span>
          </div>
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label="Name" placeholder="e.g. Sales database" value={form.name} onChange={set("name")} required />
            <Field label="Host" placeholder="db.example.com" value={form.host} onChange={set("host")} required />
            <Field label="Port" type="number" value={form.port} onChange={set("port")} required />
            <Field label="Database" value={form.database} onChange={set("database")} required />
            <Field label="Username" autoComplete="off" value={form.username} onChange={set("username")} required />
            <Field label="Password" type="password" autoComplete="new-password" value={form.password} onChange={set("password")} required />
            <label className="block space-y-1.5">
              <span className="text-sm font-medium">SSL</span>
              <select
                value={form.ssl_mode}
                onChange={set("ssl_mode")}
                className="w-full rounded-lg border border-border bg-surface px-3 py-2 text-sm outline-none focus:border-accent"
              >
                {KINDS[form.kind].ssl.map(([value, label]) => (
                  <option key={value} value={value}>
                    {label}
                  </option>
                ))}
              </select>
            </label>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <Button type="button" variant="secondary" disabled={!filled} loading={test.isPending} onClick={() => test.mutate()}>
              Test connection
            </Button>
            <Button type="submit" disabled={!filled} loading={save.isPending}>Save connection</Button>
            <Button type="button" variant="ghost" onClick={() => { setOpen(false); test.reset(); save.reset(); }}>Cancel</Button>
          </div>
          {test.isSuccess && (
            <p className="flex items-center gap-1.5 text-sm text-success">
              <CircleCheck className="size-4" aria-hidden /> Connected: {test.data.tables.length} tables found.
            </p>
          )}
          {test.isError && <Alert>{test.error.message}</Alert>}
          {save.isError && <Alert>{save.error.message}</Alert>}
        </form>
      )}

      {connections.data && connections.data.length > 0 && (
        <div className="mt-4">
          {connections.data.map((c) => <ConnectionRow key={c.id} connection={c} />)}
        </div>
      )}
    </Card>
  );
}
