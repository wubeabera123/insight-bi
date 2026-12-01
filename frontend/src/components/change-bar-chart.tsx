"use client";

import { Bar, BarChart, CartesianGrid, Cell, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

import { formatCompact, formatNumber } from "@/lib/format";
import { useTheme } from "@/lib/theme";

// Diverging pair (polarity): red = decrease, blue = increase, gray zero line.
const COLORS = {
  light: { down: "#e34948", up: "#2a78d6", grid: "#ecedf0", axis: "#868a94", zero: "#c8c6c0", surface: "#ffffff", text: "#111318" },
  dark: { down: "#e66767", up: "#3987e5", grid: "#2c2f36", axis: "#7c818c", zero: "#4a4a46", surface: "#171a21", text: "#eceef2" },
};

/** Rounds an axis end outward to a clean number: -421,329 -> -500,000; 268,054 -> 300,000. */
function niceBound(value: number): number {
  if (value === 0) return 0;
  const magnitude = 10 ** Math.floor(Math.log10(Math.abs(value)));
  return Math.sign(value) * Math.ceil(Math.abs(value) / magnitude) * magnitude;
}

export interface ChangeBarItem {
  label: string;
  change: number;
  share: number | null;
}

/** Horizontal bars of how much each segment moved; bars grow left (down) or right (up) from zero. */
export function ChangeBarChart({ items }: { items: ChangeBarItem[] }) {
  const { resolved } = useTheme();
  const c = COLORS[resolved];
  if (items.length === 0) return null;
  const height = 40 + items.length * 34;

  return (
    <div role="img" aria-label={`Change by segment: ${items.map((i) => `${i.label} ${formatNumber(i.change)}`).join(", ")}`}>
      <ResponsiveContainer width="100%" height={height}>
        <BarChart data={items} layout="vertical" margin={{ top: 4, right: 24, bottom: 4, left: 4 }} barCategoryGap={6}>
          <CartesianGrid horizontal={false} stroke={c.grid} />
          <XAxis
            type="number"
            // Always include 0: bars must grow from the zero line (an all-negative chart
            // would otherwise zoom to e.g. -450K..-150K and hide the baseline).
            domain={[(min: number) => niceBound(Math.min(min, 0)), (max: number) => niceBound(Math.max(max, 0))]}
            tickFormatter={formatCompact}
            tick={{ fill: c.axis, fontSize: 12 }}
            tickLine={false}
            axisLine={false}
          />
          <YAxis
            type="category"
            dataKey="label"
            width={180}
            tick={{ fill: c.text, fontSize: 12 }}
            tickLine={false}
            axisLine={false}
            interval={0}
          />
          <ReferenceLine x={0} stroke={c.zero} strokeWidth={1.5} />
          <Tooltip
            cursor={{ fill: resolved === "dark" ? "rgba(236,238,242,0.06)" : "rgba(17,19,24,0.05)" }}
            contentStyle={{ borderRadius: 8, borderColor: c.grid, backgroundColor: c.surface, color: c.text, fontSize: 13 }}
            labelStyle={{ color: c.text }}
            formatter={(value: number, _name, entry) => {
              const share = (entry.payload as ChangeBarItem).share;
              const sign = value > 0 ? "+" : "";
              return [`${sign}${formatNumber(value)}${share !== null ? ` · ${share}% of the change` : ""}`, "Change"];
            }}
          />
          <Bar dataKey="change" radius={3} maxBarSize={22}>
            {items.map((item) => (
              <Cell key={item.label} fill={item.change < 0 ? c.down : c.up} />
            ))}
          </Bar>
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}
