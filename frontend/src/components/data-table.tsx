import { formatCell, humanize } from "@/lib/format";

/** Generic results table: numbers right-aligned, sticky header, horizontal scroll. */
export function DataTable({
  columns,
  rows,
  maxHeight = 420,
}: {
  columns: string[];
  rows: unknown[][];
  maxHeight?: number;
}) {
  const numeric = columns.map((_, i) => rows.some((r) => typeof r[i] === "number"));
  return (
    <div className="overflow-auto rounded-lg border border-border" style={{ maxHeight }}>
      <table className="w-full text-sm">
        <thead className="sticky top-0 bg-background">
          <tr>
            {columns.map((c, i) => (
              <th
                key={c}
                scope="col"
                className={`border-b border-border px-3 py-2 font-medium whitespace-nowrap text-text-secondary ${numeric[i] ? "text-right" : "text-left"}`}
              >
                {humanize(c)}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, r) => (
            <tr key={r} className="border-b border-border last:border-0 hover:bg-background/60">
              {row.map((value, i) => (
                <td key={i} className={`px-3 py-2 whitespace-nowrap ${numeric[i] ? "text-right tabular-nums" : ""}`}>
                  {formatCell(value)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
