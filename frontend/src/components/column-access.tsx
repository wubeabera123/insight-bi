"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Lock, LockOpen } from "lucide-react";
import { useState } from "react";

import { Alert, Button, Card } from "@/components/ui";
import { api } from "@/lib/api";
import type { Dataset, TeamMember } from "@/lib/types";

/** Owners/admins: choose which columns are restricted and which members may still see them. */
export function ColumnAccess({ dataset }: { dataset: Dataset }) {
  const queryClient = useQueryClient();
  const [draft, setDraft] = useState<Record<string, string[]>>(dataset.restricted_columns);
  const members = useQuery({ queryKey: ["team"], queryFn: () => api<TeamMember[]>("/team/members") });
  const plainMembers = (members.data ?? []).filter((m) => m.role === "member");

  const save = useMutation({
    mutationFn: () => api<Dataset>(`/datasets/${dataset.id}/access`, { method: "PUT", json: { restricted_columns: draft } }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["datasets"] }),
  });

  const changed = JSON.stringify(sortKeys(draft)) !== JSON.stringify(sortKeys(dataset.restricted_columns));
  const toggleColumn = (name: string) => {
    const next = { ...draft };
    if (name in next) delete next[name];
    else next[name] = [];
    setDraft(next);
  };
  const toggleMember = (column: string, userId: string) => {
    const people = draft[column] ?? [];
    setDraft({ ...draft, [column]: people.includes(userId) ? people.filter((p) => p !== userId) : [...people, userId] });
  };

  return (
    <Card className="mb-6">
      <h2 className="font-medium">Column access</h2>
      <p className="mt-1 mb-4 text-sm text-text-secondary">
        Restricted columns are hidden from members everywhere: Ask, the dashboard, reports, alerts and this preview.
        Owners and admins always see every column. Tick members who may still see a column.
      </p>
      <ul className="divide-y divide-border rounded-lg border border-border">
        {dataset.columns.map((c) => {
          const restricted = c.name in draft;
          return (
            <li key={c.name} className="px-3 py-2.5">
              <label className="flex cursor-pointer items-center gap-3 text-sm">
                <input type="checkbox" checked={restricted} onChange={() => toggleColumn(c.name)} className="size-4 accent-accent" />
                {restricted ? <Lock className="size-4 text-warning" aria-hidden /> : <LockOpen className="size-4 text-text-muted" aria-hidden />}
                <span className="font-mono">{c.name}</span>
                <span className="text-text-muted">{restricted ? "Restricted" : "Everyone"}</span>
              </label>
              {restricted && (
                <div className="mt-2 ml-7 flex flex-wrap gap-x-4 gap-y-1.5 text-sm">
                  {plainMembers.length === 0 && (
                    <span className="text-text-muted">Only owners and admins (there are no members yet).</span>
                  )}
                  {plainMembers.map((m) => (
                    <label key={m.user_id} className="flex cursor-pointer items-center gap-1.5">
                      <input type="checkbox" checked={draft[c.name].includes(m.user_id)}
                        onChange={() => toggleMember(c.name, m.user_id)} className="size-3.5 accent-accent" />
                      {m.full_name}
                    </label>
                  ))}
                </div>
              )}
            </li>
          );
        })}
      </ul>
      {save.isError && <div className="mt-3"><Alert>{save.error.message}</Alert></div>}
      <div className="mt-4 flex items-center gap-3">
        <Button onClick={() => save.mutate()} loading={save.isPending} disabled={!changed}>Save access</Button>
        {save.isSuccess && !changed && <span className="text-sm text-success">Saved.</span>}
      </div>
    </Card>
  );
}

function sortKeys(value: Record<string, string[]>) {
  return Object.fromEntries(Object.keys(value).sort().map((k) => [k, [...value[k]].sort()]));
}
