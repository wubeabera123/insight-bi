"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { BookA, Pencil, Plus, Search, Trash2 } from "lucide-react";
import { useState } from "react";

import { Alert, Badge, Button, Card, Field, PageHeader, Spinner } from "@/components/ui";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import type { GlossaryTerm } from "@/lib/types";

interface Draft {
  term: string;
  definition: string;
  calculation: string;
  synonyms: string; // comma-separated in the form
}

const EMPTY: Draft = { term: "", definition: "", calculation: "", synonyms: "" };

function toDraft(t: GlossaryTerm): Draft {
  return { term: t.term, definition: t.definition, calculation: t.calculation ?? "", synonyms: t.synonyms.join(", ") };
}

function TermForm({ editing, onDone }: { editing: GlossaryTerm | null; onDone: () => void }) {
  const queryClient = useQueryClient();
  const [draft, setDraft] = useState<Draft>(editing ? toDraft(editing) : EMPTY);
  const set = (key: keyof Draft) => (e: { target: { value: string } }) => setDraft({ ...draft, [key]: e.target.value });

  const save = useMutation({
    mutationFn: () => {
      const json = {
        term: draft.term.trim(),
        definition: draft.definition.trim(),
        calculation: draft.calculation.trim() || null,
        synonyms: draft.synonyms.split(",").map((s) => s.trim()).filter(Boolean),
      };
      return editing
        ? api<GlossaryTerm>(`/glossary/${editing.id}`, { method: "PUT", json })
        : api<GlossaryTerm>("/glossary", { json });
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["glossary"] });
      setDraft(EMPTY);
      onDone();
    },
  });

  return (
    <Card className="mb-6">
      <h2 className="font-medium">{editing ? `Edit "${editing.term}"` : "Add a term"}</h2>
      <p className="mt-1 mb-4 text-sm text-text-secondary">
        When a question uses this term (or a synonym), the AI follows your definition.
      </p>
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          save.mutate();
        }}
      >
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Term" placeholder="Net revenue" value={draft.term} onChange={set("term")} maxLength={100} required />
          <Field label="Synonyms" placeholder="NR, net sales" hint="Other words people use, comma-separated"
            value={draft.synonyms} onChange={set("synonyms")} />
        </div>
        <label className="block space-y-1.5">
          <span className="block text-sm font-medium">Definition</span>
          <textarea
            rows={2}
            required
            maxLength={1000}
            placeholder="Revenue after discounts, excluding cancelled orders"
            value={draft.definition}
            onChange={set("definition")}
            className="w-full rounded-lg border border-border bg-surface px-3 py-2 text-sm outline-none focus:border-accent focus:ring-2 focus:ring-accent/20"
          />
        </label>
        <Field label="Calculation (optional)" placeholder="sum(total_etb - discount_etb) where status <> 'cancelled'"
          hint="A hint for the AI in terms of your columns" value={draft.calculation} onChange={set("calculation")}
          maxLength={1000} />
        {save.isError && <Alert>{save.error.message}</Alert>}
        <div className="flex gap-2">
          <Button type="submit" loading={save.isPending} disabled={!draft.term.trim() || !draft.definition.trim()}>
            {!save.isPending && (editing ? <Pencil className="size-4" aria-hidden /> : <Plus className="size-4" aria-hidden />)}
            {editing ? "Save changes" : "Add term"}
          </Button>
          {editing && <Button type="button" variant="ghost" onClick={onDone}>Cancel</Button>}
        </div>
      </form>
    </Card>
  );
}

export default function GlossaryPage() {
  const queryClient = useQueryClient();
  const { currentOrg } = useAuth();
  const canManage = currentOrg?.role === "owner" || currentOrg?.role === "admin";
  const [editing, setEditing] = useState<GlossaryTerm | null>(null);
  const [filter, setFilter] = useState("");
  const terms = useQuery({ queryKey: ["glossary"], queryFn: () => api<GlossaryTerm[]>("/glossary") });
  const remove = useMutation({
    mutationFn: (id: string) => api(`/glossary/${id}`, { method: "DELETE" }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["glossary"] }),
  });

  const needle = filter.trim().toLowerCase();
  const shown = (terms.data ?? []).filter(
    (t) => !needle || [t.term, t.definition, ...t.synonyms].some((s) => s.toLowerCase().includes(needle)),
  );

  return (
    <>
      <PageHeader
        title="Glossary"
        description="Your company's definitions, so “net revenue” means the same thing in every answer."
      />
      {/* key: a fresh form for each term being edited */}
      {canManage && <TermForm key={editing?.id ?? "new"} editing={editing} onDone={() => setEditing(null)} />}

      {terms.isLoading && <Spinner label="Loading glossary…" />}
      {terms.error && <Alert>{terms.error.message}</Alert>}
      {remove.error && <div className="mb-3"><Alert>{remove.error.message}</Alert></div>}

      {terms.data?.length === 0 && (
        <Card className="text-center">
          <BookA className="mx-auto size-8 text-text-muted" aria-hidden />
          <p className="mt-2 font-medium">No terms yet</p>
          <p className="mt-1 text-sm text-text-secondary">
            {canManage
              ? "Add the terms your team uses, like “active customer” or “gross margin”."
              : "Owners and admins can add the terms your team uses."}
          </p>
        </Card>
      )}

      {!!terms.data?.length && (
        <>
          {terms.data.length > 5 && (
            <label className="relative mb-3 block max-w-sm">
              <span className="sr-only">Filter terms</span>
              <Search className="pointer-events-none absolute top-2.5 left-3 size-4 text-text-muted" aria-hidden />
              <input value={filter} onChange={(e) => setFilter(e.target.value)} placeholder="Filter terms…"
                className="w-full rounded-lg border border-border bg-surface py-2 pr-3 pl-9 text-sm outline-none focus:border-accent" />
            </label>
          )}
          <ul className="divide-y divide-border rounded-xl border border-border bg-surface">
            {shown.map((t) => (
              <li key={t.id} className="flex gap-4 px-4 py-3">
                <div className="min-w-0 flex-1">
                  <p className="font-medium">{t.term}</p>
                  <p className="mt-0.5 text-sm text-text-secondary">{t.definition}</p>
                  {t.calculation && (
                    <p className="mt-1 font-mono text-xs break-words text-text-muted">{t.calculation}</p>
                  )}
                  {t.synonyms.length > 0 && (
                    <div className="mt-1.5 flex flex-wrap gap-1">
                      {t.synonyms.map((s) => <Badge key={s}>{s}</Badge>)}
                    </div>
                  )}
                </div>
                {canManage && (
                  <div className="shrink-0 whitespace-nowrap">
                    <Button variant="ghost" title="Edit" aria-label={`Edit ${t.term}`}
                      onClick={() => { setEditing(t); window.scrollTo({ top: 0, behavior: "smooth" }); }}>
                      <Pencil className="size-4" aria-hidden />
                    </Button>
                    <Button variant="ghost" title="Delete" aria-label={`Delete ${t.term}`}
                      loading={remove.isPending && remove.variables === t.id}
                      onClick={() => confirm(`Delete "${t.term}" from the glossary?`) && remove.mutate(t.id)}>
                      <Trash2 className="size-4" aria-hidden />
                    </Button>
                  </div>
                )}
              </li>
            ))}
            {shown.length === 0 && <li className="px-4 py-3 text-sm text-text-muted">No terms match “{filter}”.</li>}
          </ul>
        </>
      )}
    </>
  );
}
