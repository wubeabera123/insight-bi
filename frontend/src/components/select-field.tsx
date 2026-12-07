import type { ReactNode } from "react";

export const selectClass =
  "w-full rounded-lg border border-border bg-surface px-3 py-2 text-sm outline-none focus:border-accent";

/** A labelled <select>, styled like Field. */
export function Select({ label, value, onChange, children }: {
  label: string;
  value: string | number;
  onChange: (value: string) => void;
  children: ReactNode;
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

/** Time zones offered by schedules: Addis Ababa first, then the browser's own. */
export function timezones(): string[] {
  const browser = typeof Intl !== "undefined" ? Intl.DateTimeFormat().resolvedOptions().timeZone : "";
  return [...new Set(["Africa/Addis_Ababa", browser, "Africa/Nairobi", "UTC", "Europe/London", "America/New_York"].filter(Boolean))];
}
