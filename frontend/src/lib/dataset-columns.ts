// Shared helpers for pages that pick a dataset, a measure and a date column.

import type { ColumnInfo, Dataset } from "@/lib/types";

export const NUMERIC_TYPES = new Set(["integer", "number"]);
export const DATE_TYPES = new Set(["date", "datetime"]);
export const COUNT_ROWS = "__count__"; // "Number of rows" option

/** The most likely money column (total/revenue/amount/sales), else the first number, else row count. */
export function pickMetric(columns: ColumnInfo[]): string {
  const numeric = columns.filter((c) => NUMERIC_TYPES.has(c.type));
  const money = numeric.find((c) => /total|revenue|amount|sales/i.test(c.name));
  return (money ?? numeric[0])?.name ?? COUNT_ROWS;
}

/** Datasets with a date column, biggest first (transaction tables beat small lookup tables). */
export function datedDatasets(datasets: Dataset[] | undefined): Dataset[] {
  return (datasets ?? [])
    .filter((d) => d.columns.some((c) => DATE_TYPES.has(c.type)))
    .sort((x, y) => y.row_count - x.row_count);
}
