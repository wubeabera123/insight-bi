"use client";

import { Check, Code2, Copy } from "lucide-react";
import { useState } from "react";

/** Collapsible view of the generated SQL: transparency builds trust in the answer. */
export function SqlBlock({ sql, defaultOpen = false }: { sql: string; defaultOpen?: boolean }) {
  const [copied, setCopied] = useState(false);
  return (
    <details open={defaultOpen} className="group rounded-lg border border-border bg-surface">
      <summary className="flex cursor-pointer list-none items-center gap-2 px-4 py-2.5 text-sm font-medium text-text-secondary hover:text-text">
        <Code2 className="size-4" aria-hidden />
        Generated SQL
        <span className="ml-auto text-xs text-text-muted group-open:hidden">Show</span>
        <span className="ml-auto hidden text-xs text-text-muted group-open:inline">Hide</span>
      </summary>
      <div className="relative border-t border-border">
        <button
          type="button"
          onClick={async () => {
            await navigator.clipboard.writeText(sql);
            setCopied(true);
            setTimeout(() => setCopied(false), 1500);
          }}
          className="absolute top-2 right-2 rounded-md border border-border bg-surface p-1.5 text-text-secondary hover:text-text"
          aria-label="Copy SQL"
        >
          {copied ? <Check className="size-4 text-success" /> : <Copy className="size-4" />}
        </button>
        <pre className="overflow-x-auto p-4 pr-12 font-mono text-xs leading-relaxed whitespace-pre-wrap">{sql}</pre>
      </div>
    </details>
  );
}
