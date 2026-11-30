"use client";

import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import { formatCell, formatCompact, formatNumber, humanize } from "@/lib/format";
import { type ResolvedTheme, useTheme } from "@/lib/theme";

// Validated categorical slots 1-3, each with its own dark-surface step
// (same hues re-stepped for dark, not an inversion). Max 3 series per chart.
const CHART_THEME: Record<
  ResolvedTheme,
  { series: string[]; grid: string; axis: string; surface: string; text: string; cursor: string }
> = {
  light: {
    series: ["#2a78d6", "#eb6834", "#1baf7a"],
    grid: "#ecedf0",
    axis: "#868a94",
    surface: "#ffffff",
    text: "#111318",
    cursor: "rgba(17,19,24,0.05)",
  },
  dark: {
    series: ["#3987e5", "#d95926", "#199e70"],
    grid: "#2c2f36",
    axis: "#7c818c",
    surface: "#171a21",
    text: "#eceef2",
    cursor: "rgba(236,238,242,0.06)",
  },
};
const MAX_BARS = 30;
const MAX_POINTS = 400;

const TIME_NAME = /(date|month|year|week|day|quarter|period|time)/i;
const ISO_DATE = /^\d{4}-\d{2}(-\d{2})?/;

type ChartSpec =
  | { kind: "stat"; items: { label: string; value: number }[]; context?: string }
  | { kind: "line" | "bar"; series: string[]; data: Record<string, unknown>[] };

function isNumericColumn(rows: unknown[][], i: number) {
  let seen = false;
  for (const r of rows) {
    if (r[i] === null || r[i] === undefined) continue;
    if (typeof r[i] !== "number") return false;
    seen = true;
  }
  return seen;
}

function axisLabel(value: unknown): string {
  if (typeof value === "string" && ISO_DATE.test(value)) {
    const day = value.slice(0, 10);
    return day.endsWith("-01") ? day.slice(0, 7) : day; // month buckets -> "2026-10"
  }
  return formatCell(value);
}

/** Decides what (if any) chart fits a query result. */
export function pickChart(columns: string[], rows: unknown[][]): ChartSpec | null {
  if (rows.length === 0 || columns.length === 0) return null;
  let numeric = columns.map((_, i) => i).filter((i) => isNumericColumn(rows, i));
  if (numeric.length === 0) return null;

  if (rows.length === 1) {
    const textCol = columns.findIndex((_, i) => !numeric.includes(i));
    return {
      kind: "stat",
      items: numeric.slice(0, 4).map((i) => ({ label: humanize(columns[i]), value: rows[0][i] as number })),
      context: textCol >= 0 ? formatCell(rows[0][textCol]) : undefined,
    };
  }

  let labelIdx = columns.findIndex((_, i) => !numeric.includes(i));
  if (labelIdx === -1) {
    // All numeric, e.g. (month, revenue): use the first column as the x-axis if it names a period.
    if (columns.length < 2 || !TIME_NAME.test(columns[0])) return null;
    labelIdx = 0;
    numeric = numeric.filter((i) => i !== 0);
  }
  const series = numeric.slice(0, 3);
  if (series.length === 0) return null;

  const firstLabel = rows.find((r) => r[labelIdx] != null)?.[labelIdx];
  const timeLike = TIME_NAME.test(columns[labelIdx]) || (typeof firstLabel === "string" && ISO_DATE.test(firstLabel));
  const kind = timeLike ? "line" : "bar";
  if (rows.length > (kind === "bar" ? MAX_BARS : MAX_POINTS)) return null;

  const data = rows.map((r) => {
    const point: Record<string, unknown> = { __label: axisLabel(r[labelIdx]) };
    for (const i of series) point[columns[i]] = r[i];
    return point;
  });
  return { kind, series: series.map((i) => columns[i]), data };
}

function StatTiles({ spec }: { spec: Extract<ChartSpec, { kind: "stat" }> }) {
  return (
    <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
      {spec.items.map((item) => (
        <div key={item.label} className="rounded-xl border border-border bg-surface p-4">
          <p className="text-sm text-text-secondary">{item.label}</p>
          <p className="mt-1 text-3xl font-semibold tracking-tight tabular-nums">{formatNumber(item.value)}</p>
          {spec.context && <p className="mt-1 text-sm text-text-muted">{spec.context}</p>}
        </div>
      ))}
    </div>
  );
}

export function ResultChart({ columns, rows }: { columns: string[]; rows: unknown[][] }) {
  const { resolved } = useTheme();
  const spec = pickChart(columns, rows);
  if (!spec) return null;
  if (spec.kind === "stat") return <StatTiles spec={spec} />;

  const t = CHART_THEME[resolved];
  const common = {
    data: spec.data,
    margin: { top: 8, right: 16, bottom: 4, left: 4 },
  };
  // Recharts only recognizes axes/grid as DIRECT children, so pass a keyed
  // array (a <>fragment</> would hide them from Recharts).
  const axes = [
    <CartesianGrid key="grid" vertical={false} stroke={t.grid} />,
    <XAxis
      key="x"
      dataKey="__label"
      tick={{ fill: t.axis, fontSize: 12 }}
      tickLine={false}
      axisLine={{ stroke: t.grid }}
      interval="preserveStartEnd"
      minTickGap={16}
    />,
    <YAxis key="y" tickFormatter={formatCompact} tick={{ fill: t.axis, fontSize: 12 }} tickLine={false} axisLine={false} width={56} />,
    <Tooltip
      key="tooltip"
      formatter={(value: number, name: string) => [formatNumber(value), name]}
      contentStyle={{ borderRadius: 8, borderColor: t.grid, backgroundColor: t.surface, color: t.text, fontSize: 13 }}
      labelStyle={{ color: t.text }}
      itemStyle={{ color: t.text }}
      cursor={spec.kind === "bar" ? { fill: t.cursor } : { stroke: t.axis, strokeDasharray: "3 3" }}
    />,
    ...(spec.series.length > 1
      ? [<Legend key="legend" iconType="circle" wrapperStyle={{ fontSize: 13, color: t.text }} />]
      : []),
  ];

  return (
    <div className="rounded-xl border border-border bg-chart-surface p-4" role="img" aria-label={`${spec.kind} chart of ${spec.series.map(humanize).join(", ")}`}>
      {spec.series.length === 1 && <p className="mb-2 text-sm font-medium text-text-secondary">{humanize(spec.series[0])}</p>}
      <ResponsiveContainer width="100%" height={300}>
        {spec.kind === "bar" ? (
          <BarChart {...common} barCategoryGap="20%" barGap={2}>
            {axes}
            {spec.series.map((s, i) => (
              <Bar key={s} dataKey={s} name={humanize(s)} fill={t.series[i]} radius={[4, 4, 0, 0]} maxBarSize={48} />
            ))}
          </BarChart>
        ) : (
          <LineChart {...common}>
            {axes}
            {spec.series.map((s, i) => (
              <Line
                key={s}
                dataKey={s}
                name={humanize(s)}
                stroke={t.series[i]}
                strokeWidth={2}
                dot={spec.data.length <= 24 ? { r: 3, strokeWidth: 0, fill: t.series[i] } : false}
                activeDot={{ r: 5, stroke: t.surface, strokeWidth: 2 }}
                type="monotone"
              />
            ))}
          </LineChart>
        )}
      </ResponsiveContainer>
    </div>
  );
}
