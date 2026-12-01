"use client";

import { useMutation, useQuery } from "@tanstack/react-query";
import { ArrowRight, Info, Minus, Sparkles, TrendingDown, TrendingUp } from "lucide-react";
import Link from "next/link";
import { useEffect, useMemo, useState } from "react";

import { ChangeBarChart } from "@/components/change-bar-chart";
import { Alert, Button, Card, PageHeader, Spinner } from "@/components/ui";
import { api } from "@/lib/api";
import { formatNumber } from "@/lib/format";
import { defaultMonths, monthToPeriod } from "@/lib/periods";
import type { ChangeAnalysis, ChangeDimension, ChangeRequest, ColumnInfo, Dataset } from "@/lib/types";

const NUMERIC = new Set(["integer", "number"]);
const DATES = new Set(["date", "datetime"]);
const COUNT_ROWS = "__count__";

function pickMetric(columns: ColumnInfo[]): string {
  const numeric = columns.filter((c) => NUMERIC.has(c.type));
  const money = numeric.find((c) => /total|revenue|amount|sales/i.test(c.name));
  return (money ?? numeric[0])?.name ?? COUNT_ROWS;
}

function signed(n: number) {
  return `${n > 0 ? "+" : ""}${formatNumber(n)}`;
}

function pctText(n: number | null) {
  return n === null ? "new" : `${n > 0 ? "+" : ""}${n}%`;
}

function Select({ label, value, onChange, children }: { label: string; value: string; onChange: (v: string) => void; children: React.ReactNode }) {
  return (
    <label className="block min-w-40 flex-1 space-y-1.5">
      <span className="text-sm font-medium">{label}</span>
      <select
        value={value}
        onChange={(e) => onChange(e.target.value)}
        className="w-full rounded-lg border border-border bg-surface px-3 py-2 text-sm outline-none focus:border-accent"
      >
        {children}
      </select>
    </label>
  );
}

function MonthInput({ label, value, onChange }: { label: string; value: string; onChange: (v: string) => void }) {
  return (
    <label className="block min-w-36 space-y-1.5">
      <span className="text-sm font-medium">{label}</span>
      <input
        type="month"
        value={value}
        onChange={(e) => onChange(e.target.value)}
        className="w-full rounded-lg border border-border bg-surface px-3 py-2 text-sm outline-none focus:border-accent"
      />
    </label>
  );
}

function Kpis({ a }: { a: ChangeAnalysis }) {
  const down = a.change < 0;
  const flat = a.change === 0;
  const Trend = flat ? Minus : down ? TrendingDown : TrendingUp;
  const tone = flat ? "text-text-secondary" : down ? "text-danger" : "text-success";
  return (
    <div className="grid gap-3 sm:grid-cols-3">
      <Card>
        <p className="text-sm text-text-secondary">{a.period_a.label}</p>
        <p className="mt-1 text-2xl font-semibold tabular-nums">{formatNumber(a.total_a)}</p>
        <p className="text-xs text-text-muted">{a.metric_label}</p>
      </Card>
      <Card>
        <p className="text-sm text-text-secondary">{a.period_b.label}</p>
        <p className="mt-1 text-2xl font-semibold tabular-nums">{formatNumber(a.total_b)}</p>
        <p className="text-xs text-text-muted">{a.metric_label}</p>
      </Card>
      <Card>
        <p className="text-sm text-text-secondary">Change</p>
        <p className={`mt-1 flex items-center gap-2 text-2xl font-semibold tabular-nums ${tone}`}>
          <Trend className="size-5" aria-hidden />
          {flat ? "No change" : pctText(a.change_pct)}
        </p>
        <p className="text-xs text-text-muted tabular-nums">{signed(a.change)}</p>
      </Card>
    </div>
  );
}

function Summary({ request }: { request: ChangeRequest }) {
  const summary = useMutation({
    mutationFn: () => api<{ summary: string | null }>("/insights/change/summary", { json: request }),
  });
  useEffect(() => summary.reset(), [request]); // eslint-disable-line react-hooks/exhaustive-deps

  // Lines look like "Headline: ..."; the label is shown in bold.
  const lines = (summary.data?.summary ?? "")
    .replace(/\*\*/g, "")
    .split("\n")
    .map((l) => l.replace(/^\s*[-*•]\s*/, "").trim())
    .filter(Boolean)
    .map((l) => {
      const m = l.match(/^(Headline|Drivers|Spread|Next):\s*(.*)$/i);
      return m ? { label: m[1], text: m[2] } : { label: null, text: l };
    });

  return (
    <Card className="border-info-border bg-accent-soft/60">
      <div className="flex gap-3">
        <Sparkles className="mt-0.5 size-5 shrink-0 text-accent" aria-hidden />
        <div className="min-w-0 flex-1 text-sm leading-relaxed">
          {summary.isIdle && (
            <div className="flex flex-wrap items-center justify-between gap-3">
              <span className="text-text-secondary">Get a plain-language summary of these numbers.</span>
              <Button variant="secondary" onClick={() => summary.mutate()}>
                Summarize with AI
              </Button>
            </div>
          )}
          {summary.isPending && <Spinner label="Writing a summary from the numbers below… (1–3 min on a local CPU model, a few seconds on a hosted one)" />}
          {summary.isError && <span className="text-text-secondary">Summary unavailable: {summary.error.message}</span>}
          {summary.isSuccess &&
            (lines.length ? (
              <ul className="space-y-1.5">
                {lines.map((l, i) => (
                  <li key={i}>
                    {l.label && <span className="font-semibold">{l.label}: </span>}
                    {l.text}
                  </li>
                ))}
              </ul>
            ) : (
              <span className="text-text-secondary">No summary was returned.</span>
            ))}
        </div>
      </div>
    </Card>
  );
}

function DimensionBreakdown({ dimensions, analysis }: { dimensions: ChangeDimension[]; analysis: ChangeAnalysis }) {
  const [selected, setSelected] = useState(dimensions[0]?.column);
  const dim = dimensions.find((d) => d.column === selected) ?? dimensions[0];
  if (!dim) return null;
  return (
    <Card>
      <h2 className="font-medium">Breakdown</h2>
      <div className="mt-3 mb-4 flex flex-wrap gap-2" role="tablist" aria-label="Dimension">
        {dimensions.map((d) => (
          <button
            key={d.column}
            role="tab"
            aria-selected={d.column === dim.column}
            onClick={() => setSelected(d.column)}
            className={`rounded-full border px-3 py-1 text-xs font-medium ${
              d.column === dim.column ? "border-accent bg-accent-soft text-accent" : "border-border text-text-secondary hover:text-text"
            }`}
          >
            {d.label}
          </button>
        ))}
      </div>
      <ChangeBarChart items={dim.segments.map((s) => ({ label: s.value, change: s.change, share: s.share_of_change }))} />
      <div className="mt-4 overflow-x-auto rounded-lg border border-border">
        <table className="w-full text-sm">
          <thead className="bg-background text-text-secondary">
            <tr>
              <th scope="col" className="px-3 py-2 text-left font-medium">{dim.label}</th>
              <th scope="col" className="px-3 py-2 text-right font-medium">{analysis.period_a.label}</th>
              <th scope="col" className="px-3 py-2 text-right font-medium">{analysis.period_b.label}</th>
              <th scope="col" className="px-3 py-2 text-right font-medium">Change</th>
              <th scope="col" className="px-3 py-2 text-right font-medium">Change %</th>
              <th scope="col" className="px-3 py-2 text-right font-medium">Share of total change</th>
            </tr>
          </thead>
          <tbody>
            {dim.segments.map((s) => (
              <tr key={s.value} className="border-t border-border">
                <td className="px-3 py-2">{s.value}</td>
                <td className="px-3 py-2 text-right tabular-nums">{formatNumber(s.a)}</td>
                <td className="px-3 py-2 text-right tabular-nums">{formatNumber(s.b)}</td>
                <td className={`px-3 py-2 text-right tabular-nums ${s.change < 0 ? "text-danger" : s.change > 0 ? "text-success" : ""}`}>
                  {signed(s.change)}
                </td>
                <td className="px-3 py-2 text-right tabular-nums">{pctText(s.change_pct)}</td>
                <td className="px-3 py-2 text-right tabular-nums">{s.share_of_change === null ? "—" : `${s.share_of_change}%`}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Card>
  );
}

export default function InsightsPage() {
  const datasets = useQuery({ queryKey: ["datasets"], queryFn: () => api<Dataset[]>("/datasets") });
  // Datasets with a date column, biggest first: transaction tables (sales) beat small lookup tables.
  const usable = useMemo(
    () =>
      (datasets.data ?? [])
        .filter((d) => d.columns.some((c) => DATES.has(c.type)))
        .sort((x, y) => y.row_count - x.row_count),
    [datasets.data],
  );

  const [datasetId, setDatasetId] = useState("");
  const [metric, setMetric] = useState(COUNT_ROWS);
  const [dateColumn, setDateColumn] = useState("");
  const [monthA, setMonthA] = useState("");
  const [monthB, setMonthB] = useState("");

  const dataset = usable.find((d) => d.id === datasetId);

  // Pick the first suitable dataset once loaded.
  useEffect(() => {
    if (!datasetId && usable.length) setDatasetId(usable[0].id);
  }, [usable, datasetId]);

  // Sensible defaults whenever the dataset changes: money column + last complete month vs previous.
  useEffect(() => {
    if (!dataset) return;
    const dateCol = dataset.columns.find((c) => DATES.has(c.type));
    setMetric(pickMetric(dataset.columns));
    setDateColumn(dateCol?.name ?? "");
    const months = defaultMonths(dateCol?.max ? String(dateCol.max) : null);
    if (months) {
      setMonthA(months.a);
      setMonthB(months.b);
    }
  }, [dataset]);

  const request: ChangeRequest | null =
    dataset && dateColumn && monthA && monthB
      ? {
          dataset_id: dataset.id,
          metric: metric === COUNT_ROWS ? null : metric,
          date_column: dateColumn,
          period_a: monthToPeriod(monthA),
          period_b: monthToPeriod(monthB),
        }
      : null;

  // Exact numbers are fast (no AI), so they recompute as soon as inputs change.
  const analysis = useQuery({
    queryKey: ["insights-change", request],
    queryFn: () => api<ChangeAnalysis>("/insights/change", { json: request }),
    enabled: !!request && monthA !== monthB,
  });

  const a = analysis.data;
  const dateInfo = dataset?.columns.find((c) => c.name === dateColumn);
  const dateRange = dateInfo?.min && dateInfo?.max ? `${String(dateInfo.min).slice(0, 10)} to ${String(dateInfo.max).slice(0, 10)}` : null;

  return (
    <>
      <PageHeader
        title="Explain a change"
        description="Why did a number go up or down? See exactly which branches, products or categories drove it."
      />

      {datasets.isLoading && <Spinner label="Loading datasets…" />}
      {datasets.data && usable.length === 0 && (
        <Alert kind="info">
          This needs a dataset with a date column. <Link href="/datasets" className="font-medium underline">Upload one</Link> first.
        </Alert>
      )}

      {dataset && (
        <Card className="mb-6">
          <div className="flex flex-wrap items-end gap-3">
            <Select label="Dataset" value={datasetId} onChange={setDatasetId}>
              {usable.map((d) => (
                <option key={d.id} value={d.id}>{d.name}</option>
              ))}
            </Select>
            <Select label="Measure" value={metric} onChange={setMetric}>
              {dataset.columns.filter((c) => NUMERIC.has(c.type)).map((c) => (
                <option key={c.name} value={c.name}>{c.original_name}</option>
              ))}
              <option value={COUNT_ROWS}>Number of rows</option>
            </Select>
            {dataset.columns.filter((c) => DATES.has(c.type)).length > 1 && (
              <Select label="Date column" value={dateColumn} onChange={setDateColumn}>
                {dataset.columns.filter((c) => DATES.has(c.type)).map((c) => (
                  <option key={c.name} value={c.name}>{c.original_name}</option>
                ))}
              </Select>
            )}
            <MonthInput label="Compare" value={monthA} onChange={setMonthA} />
            <ArrowRight className="mb-2.5 size-4 text-text-muted" aria-hidden />
            <MonthInput label="With" value={monthB} onChange={setMonthB} />
          </div>
          {monthA && monthA === monthB && <p className="mt-3 text-sm text-warning">Pick two different months.</p>}
        </Card>
      )}

      {analysis.isLoading && <Spinner label="Analyzing…" />}
      {analysis.isError && <Alert>{analysis.error.message}</Alert>}

      {a && a.total_a === 0 && a.total_b === 0 && (
        <Alert kind="info" title="No data in either month">
          {dateRange ? `This dataset covers ${dateRange}. ` : ""}Pick months inside that range.
        </Alert>
      )}

      {a && request && (a.total_a !== 0 || a.total_b !== 0) && (
        <div className="space-y-6">
          <Kpis a={a} />
          <Summary request={request} />

          {a.top_drivers.length > 0 && (
            <Card>
              <h2 className="font-medium">Biggest drivers of the {a.change < 0 ? "decrease" : "increase"}</h2>
              <p className="mt-1 mb-4 text-sm text-text-secondary">
                Segments that moved the most in the same direction as the total. Overlapping slices (e.g. a city and its only
                branch) are shown once.
              </p>
              <ChangeBarChart
                items={a.top_drivers.map((d) => ({
                  label: `${d.dimension_label}: ${d.segment.value}`,
                  change: d.segment.change,
                  share: d.segment.share_of_change,
                }))}
              />
            </Card>
          )}

          <DimensionBreakdown key={a.dataset_id + a.metric} dimensions={a.dimensions} analysis={a} />

          <p className="flex gap-2 text-xs text-text-muted">
            <Info className="mt-0.5 size-3.5 shrink-0" aria-hidden />
            Shares of the change in one breakdown add up to 100%; a segment can exceed 100% when others moved the opposite way.
            This shows where the change happened, not why — a few large orders can cause big swings in small segments.
          </p>
        </div>
      )}
    </>
  );
}
