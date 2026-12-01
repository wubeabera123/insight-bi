"use client";

import { useQuery } from "@tanstack/react-query";
import { CircleCheck, Info, TriangleAlert } from "lucide-react";
import Link from "next/link";
import { useEffect, useMemo, useState } from "react";

import { ForecastChart } from "@/components/forecast-chart";
import { Alert, Card, PageHeader, Spinner } from "@/components/ui";
import { api } from "@/lib/api";
import { COUNT_ROWS, DATE_TYPES, NUMERIC_TYPES, datedDatasets, pickMetric } from "@/lib/dataset-columns";
import { formatNumber } from "@/lib/format";
import type { Dataset, ForecastResult } from "@/lib/types";

function monthName(month: string) {
  const [y, m] = month.split("-").map(Number);
  return new Date(Date.UTC(y, m - 1, 1)).toLocaleString("en-US", { month: "long", year: "numeric", timeZone: "UTC" });
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <label className="block min-w-40 flex-1 space-y-1.5">
      <span className="text-sm font-medium">{label}</span>
      {children}
    </label>
  );
}

const selectClass = "w-full rounded-lg border border-border bg-surface px-3 py-2 text-sm outline-none focus:border-accent";

function BacktestCard({ r }: { r: ForecastResult }) {
  const b = r.backtest;
  if (!b) return null;
  const Icon = b.beats_naive ? CircleCheck : TriangleAlert;
  return (
    <Card>
      <h2 className="flex items-center gap-2 font-medium">
        <Icon className={`size-4 ${b.beats_naive ? "text-success" : "text-warning"}`} aria-hidden />
        How accurate is this? Tested on {monthName(b.months[0])} – {monthName(b.months[b.months.length - 1])}
      </h2>
      <p className="mt-1 text-sm text-text-secondary">
        We hid these months, forecast them from the data before, and compared with what really happened. On average the
        model was off by <strong className="text-text">{b.model_mape}%</strong>; simply guessing &ldquo;same as last month&rdquo; was off by{" "}
        <strong className="text-text">{b.naive_mape}%</strong>.{" "}
        {b.beats_naive ? "The model is the better guess." : "The model did not beat the simple guess here."}
      </p>
      <div className="mt-3 overflow-x-auto rounded-lg border border-border">
        <table className="w-full text-sm">
          <thead className="bg-background text-text-secondary">
            <tr>
              <th scope="col" className="px-3 py-2 text-left font-medium">Month</th>
              <th scope="col" className="px-3 py-2 text-right font-medium">Actual</th>
              <th scope="col" className="px-3 py-2 text-right font-medium">Model forecast</th>
              <th scope="col" className="px-3 py-2 text-right font-medium">&ldquo;Same as last month&rdquo;</th>
            </tr>
          </thead>
          <tbody>
            {b.months.map((m, i) => (
              <tr key={m} className="border-t border-border">
                <td className="px-3 py-2">{monthName(m)}</td>
                <td className="px-3 py-2 text-right tabular-nums">{formatNumber(b.actual[i])}</td>
                <td className="px-3 py-2 text-right tabular-nums">{formatNumber(b.model[i])}</td>
                <td className="px-3 py-2 text-right tabular-nums">{formatNumber(b.naive[i])}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Card>
  );
}

export default function ForecastPage() {
  const datasets = useQuery({ queryKey: ["datasets"], queryFn: () => api<Dataset[]>("/datasets") });
  const usable = useMemo(() => datedDatasets(datasets.data), [datasets.data]);

  const [datasetId, setDatasetId] = useState("");
  const [metric, setMetric] = useState(COUNT_ROWS);
  const [dateColumn, setDateColumn] = useState("");
  const [horizon, setHorizon] = useState(3);
  const dataset = usable.find((d) => d.id === datasetId);

  useEffect(() => {
    if (!datasetId && usable.length) setDatasetId(usable[0].id);
  }, [usable, datasetId]);

  useEffect(() => {
    if (!dataset) return;
    setMetric(pickMetric(dataset.columns));
    setDateColumn(dataset.columns.find((c) => DATE_TYPES.has(c.type))?.name ?? "");
  }, [dataset]);

  const request =
    dataset && dateColumn
      ? { dataset_id: dataset.id, metric: metric === COUNT_ROWS ? null : metric, date_column: dateColumn, horizon_months: horizon }
      : null;

  const result = useQuery({
    queryKey: ["forecast", request],
    queryFn: () => api<ForecastResult>("/insights/forecast", { json: request }),
    enabled: !!request,
  });
  const r = result.data;
  const futureTotal = r?.forecast.reduce((sum, f) => sum + (f.actual_part ? 0 : f.value), 0) ?? 0;
  const fullMonths = r?.forecast.filter((f) => !f.actual_part) ?? [];

  return (
    <>
      <PageHeader title="Forecast" description="Where is this number heading? A statistical forecast with a realistic range, and a test of how accurate it is." />

      {datasets.isLoading && <Spinner label="Loading datasets…" />}
      {datasets.data && usable.length === 0 && (
        <Alert kind="info">
          Forecasting needs a dataset with a date column. <Link href="/datasets" className="font-medium underline">Upload one</Link> first.
        </Alert>
      )}

      {dataset && (
        <Card className="mb-6">
          <div className="flex flex-wrap items-end gap-3">
            <Field label="Dataset">
              <select className={selectClass} value={datasetId} onChange={(e) => setDatasetId(e.target.value)}>
                {usable.map((d) => (
                  <option key={d.id} value={d.id}>{d.name}</option>
                ))}
              </select>
            </Field>
            <Field label="Measure">
              <select className={selectClass} value={metric} onChange={(e) => setMetric(e.target.value)}>
                {dataset.columns.filter((c) => NUMERIC_TYPES.has(c.type)).map((c) => (
                  <option key={c.name} value={c.name}>{c.original_name}</option>
                ))}
                <option value={COUNT_ROWS}>Number of rows</option>
              </select>
            </Field>
            {dataset.columns.filter((c) => DATE_TYPES.has(c.type)).length > 1 && (
              <Field label="Date column">
                <select className={selectClass} value={dateColumn} onChange={(e) => setDateColumn(e.target.value)}>
                  {dataset.columns.filter((c) => DATE_TYPES.has(c.type)).map((c) => (
                    <option key={c.name} value={c.name}>{c.original_name}</option>
                  ))}
                </select>
              </Field>
            )}
            <Field label="Months ahead">
              <select className={selectClass} value={horizon} onChange={(e) => setHorizon(Number(e.target.value))}>
                {[1, 2, 3, 4, 5, 6].map((n) => (
                  <option key={n} value={n}>{n}</option>
                ))}
              </select>
            </Field>
          </div>
        </Card>
      )}

      {result.isLoading && <Spinner label="Fitting the model and simulating 500 possible futures…" />}
      {result.isError && <Alert>{result.error.message}</Alert>}

      {r && (
        <div className="space-y-6">
          <div className="grid gap-3 sm:grid-cols-2">
            <Card>
              <p className="text-sm text-text-secondary">
                Forecast for the next {fullMonths.length} full month{fullMonths.length === 1 ? "" : "s"}
              </p>
              <p className="mt-1 text-2xl font-semibold tabular-nums">{formatNumber(Math.round(futureTotal))}</p>
              <p className="text-xs text-text-muted">{r.metric_label}, total</p>
            </Card>
            <Card>
              <p className="text-sm text-text-secondary">Last complete month ({monthName(r.history[r.history.length - 1].month)})</p>
              <p className="mt-1 text-2xl font-semibold tabular-nums">{formatNumber(r.history[r.history.length - 1].value)}</p>
              <p className="text-xs text-text-muted">{r.metric_label}, actual</p>
            </Card>
          </div>

          <Card>
            <h2 className="mb-3 font-medium">{r.metric_label} per month</h2>
            <ForecastChart history={r.history} forecast={r.forecast} />
            <div className="mt-4 overflow-x-auto rounded-lg border border-border">
              <table className="w-full text-sm">
                <thead className="bg-background text-text-secondary">
                  <tr>
                    <th scope="col" className="px-3 py-2 text-left font-medium">Month</th>
                    <th scope="col" className="px-3 py-2 text-right font-medium">Forecast</th>
                    <th scope="col" className="px-3 py-2 text-right font-medium">80% range</th>
                  </tr>
                </thead>
                <tbody>
                  {r.forecast.map((f) => (
                    <tr key={f.month} className="border-t border-border">
                      <td className="px-3 py-2">
                        {monthName(f.month)}
                        {f.actual_part !== null && (
                          <span className="ml-2 text-xs text-text-muted">
                            ({f.actual_days} days actual: {formatNumber(f.actual_part)}, rest forecast)
                          </span>
                        )}
                      </td>
                      <td className="px-3 py-2 text-right tabular-nums">{formatNumber(Math.round(f.value))}</td>
                      <td className="px-3 py-2 text-right tabular-nums text-text-secondary">
                        {formatNumber(Math.round(f.low ?? f.value))} – {formatNumber(Math.round(f.high ?? f.value))}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>

          <BacktestCard r={r} />

          <div className="space-y-2 text-xs text-text-muted">
            {r.notes.map((n) => (
              <p key={n} className="flex gap-2">
                <TriangleAlert className="mt-0.5 size-3.5 shrink-0" aria-hidden /> {n}
              </p>
            ))}
            <p className="flex gap-2">
              <Info className="mt-0.5 size-3.5 shrink-0" aria-hidden /> Method: {r.method}. The 80% range means that, if the
              recent patterns continue, 8 out of 10 simulated futures land inside it.
            </p>
          </div>
        </div>
      )}
    </>
  );
}
