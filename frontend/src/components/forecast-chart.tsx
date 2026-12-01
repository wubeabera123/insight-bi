"use client";

import { Area, CartesianGrid, ComposedChart, Legend, Line, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

import { formatCompact, formatNumber } from "@/lib/format";
import { useTheme } from "@/lib/theme";
import type { MonthPoint } from "@/lib/types";

const COLORS = {
  light: { actual: "#2a78d6", forecast: "#eb6834", grid: "#ecedf0", axis: "#868a94", surface: "#ffffff", text: "#111318" },
  dark: { actual: "#3987e5", forecast: "#d95926", grid: "#2c2f36", axis: "#7c818c", surface: "#171a21", text: "#eceef2" },
};

function monthLabel(month: string) {
  const [y, m] = month.split("-").map(Number);
  return new Date(Date.UTC(y, m - 1, 1)).toLocaleString("en-US", { month: "short", year: "2-digit", timeZone: "UTC" });
}

interface Row {
  month: string;
  actual?: number;
  forecast?: number;
  range?: [number, number];
}

/** Solid line = what happened, dashed line = forecast, shaded band = 80% range. */
export function ForecastChart({ history, forecast }: { history: MonthPoint[]; forecast: MonthPoint[] }) {
  const { resolved } = useTheme();
  const c = COLORS[resolved];

  const rows: Row[] = history.map((h) => ({ month: monthLabel(h.month), actual: h.value }));
  // Start the forecast line and band at the last real month so the two lines connect.
  const last = history[history.length - 1];
  if (last) {
    rows[rows.length - 1].forecast = last.value;
    rows[rows.length - 1].range = [last.value, last.value];
  }
  for (const f of forecast) {
    rows.push({ month: monthLabel(f.month), forecast: f.value, range: [f.low ?? f.value, f.high ?? f.value] });
  }

  return (
    <div role="img" aria-label={`Monthly history and forecast: ${forecast.map((f) => `${f.month} ${formatNumber(f.value)}`).join(", ")}`}>
      <ResponsiveContainer width="100%" height={340}>
        <ComposedChart data={rows} margin={{ top: 8, right: 16, bottom: 4, left: 4 }}>
          <CartesianGrid vertical={false} stroke={c.grid} />
          <XAxis dataKey="month" tick={{ fill: c.axis, fontSize: 12 }} tickLine={false} axisLine={{ stroke: c.grid }} interval="preserveStartEnd" minTickGap={12} />
          <YAxis tickFormatter={formatCompact} tick={{ fill: c.axis, fontSize: 12 }} tickLine={false} axisLine={false} width={56} domain={[0, "auto"]} />
          <Tooltip
            contentStyle={{ borderRadius: 8, borderColor: c.grid, backgroundColor: c.surface, color: c.text, fontSize: 13 }}
            labelStyle={{ color: c.text }}
            formatter={(value: number | [number, number], name: string) =>
              Array.isArray(value) ? [`${formatNumber(value[0])} – ${formatNumber(value[1])}`, name] : [formatNumber(value), name]
            }
          />
          <Legend iconType="plainline" wrapperStyle={{ fontSize: 13, color: c.text }} />
          <Area dataKey="range" name="80% range" stroke="none" fill={c.forecast} fillOpacity={0.15} isAnimationActive={false} />
          <Line dataKey="actual" name="Actual" stroke={c.actual} strokeWidth={2} dot={{ r: 3, strokeWidth: 0, fill: c.actual }} isAnimationActive={false} />
          <Line
            dataKey="forecast"
            name="Forecast"
            stroke={c.forecast}
            strokeWidth={2}
            strokeDasharray="6 4"
            dot={{ r: 3, strokeWidth: 0, fill: c.forecast }}
            isAnimationActive={false}
          />
        </ComposedChart>
      </ResponsiveContainer>
    </div>
  );
}
