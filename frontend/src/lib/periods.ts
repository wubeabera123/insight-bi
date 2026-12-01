// Month helpers for comparing periods. Values are "YYYY-MM" (what <input type="month"> uses).

import type { PeriodRange } from "@/lib/types";

const pad = (n: number) => String(n).padStart(2, "0");

export function monthToPeriod(month: string): PeriodRange {
  const [y, m] = month.split("-").map(Number);
  const next = m === 12 ? `${y + 1}-01` : `${y}-${pad(m + 1)}`;
  return { start: `${month}-01`, end: `${next}-01` };
}

export function shiftMonth(month: string, delta: number): string {
  const [y, m] = month.split("-").map(Number);
  const index = y * 12 + (m - 1) + delta;
  return `${Math.floor(index / 12)}-${pad((index % 12) + 1)}`;
}

/**
 * Default comparison: the latest COMPLETE month in the data vs. the month before.
 * Data ending 2026-11-27 -> October 2026 vs September 2026 (November is partial).
 */
export function defaultMonths(maxDate: string | null | undefined): { a: string; b: string } | null {
  if (!maxDate || !/^\d{4}-\d{2}-\d{2}/.test(maxDate)) return null;
  const day = maxDate.slice(0, 10);
  const month = day.slice(0, 7);
  const lastDayOfMonth = monthToPeriod(shiftMonth(month, 1)).start; // first day of next month
  const isMonthEnd = new Date(`${lastDayOfMonth}T00:00:00Z`).getTime() - new Date(`${day}T00:00:00Z`).getTime() === 86_400_000;
  const b = isMonthEnd ? month : shiftMonth(month, -1);
  return { a: shiftMonth(b, -1), b };
}
