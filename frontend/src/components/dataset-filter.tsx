"use client";

import type { Dataset } from "@/lib/types";

/** "All datasets / Sales / Employees…" pill selector. value "" means all. Hidden with < 2 datasets. */
export function DatasetFilter({
  datasets,
  value,
  onChange,
  label,
}: {
  datasets: Dataset[];
  value: string;
  onChange: (id: string) => void;
  label: string;
}) {
  if (datasets.length < 2) return null;
  return (
    <div className="mb-3 flex flex-wrap items-center gap-2" role="radiogroup" aria-label={label}>
      <span className="text-xs text-text-muted">{label}:</span>
      {[{ id: "", name: "All datasets" }, ...datasets].map((d) => (
        <button
          key={d.id || "all"}
          type="button"
          role="radio"
          aria-checked={value === d.id}
          onClick={() => onChange(d.id)}
          className={`rounded-full border px-3 py-1 text-xs font-medium ${
            value === d.id ? "border-accent bg-accent-soft text-accent" : "border-border text-text-secondary hover:text-text"
          }`}
        >
          {d.name}
        </button>
      ))}
    </div>
  );
}

/** Datasets newest first: the order both selectors use. */
export function newestFirst(datasets: Dataset[] | undefined): Dataset[] {
  return [...(datasets ?? [])].sort((a, b) => b.created_at.localeCompare(a.created_at));
}
