"use client";

import { useMutation } from "@tanstack/react-query";
import { Download, FileSpreadsheet, FileText, Presentation } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import { Button } from "@/components/ui";
import { download } from "@/lib/api";

const FORMATS = [
  { format: "xlsx", label: "Excel", hint: "All rows, with a chart", icon: FileSpreadsheet },
  { format: "pdf", label: "PDF", hint: "A report to share or print", icon: FileText },
  { format: "pptx", label: "PowerPoint", hint: "Slides with editable charts", icon: Presentation },
] as const;

/** "Export" button with a small menu: downloads `path?format=...` (an answer or the dashboard). */
export function ExportMenu({ path, compact = false }: { path: string; compact?: boolean }) {
  const [open, setOpen] = useState(false);
  const [toLeft, setToLeft] = useState(false); // open toward the side with room (headers wrap on small screens)
  const ref = useRef<HTMLDivElement>(null);
  const run = useMutation({
    mutationFn: (format: string) => download(`${path}?format=${format}`, `insightbi-export.${format}`),
  });

  useEffect(() => {
    if (!open) return;
    const close = (e: MouseEvent | KeyboardEvent) => {
      if (e instanceof KeyboardEvent ? e.key === "Escape" : !ref.current?.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", close);
    document.addEventListener("keydown", close);
    return () => {
      document.removeEventListener("mousedown", close);
      document.removeEventListener("keydown", close);
    };
  }, [open]);

  return (
    <div ref={ref} className={`relative inline-flex flex-col ${toLeft ? "items-end" : "items-start"}`}>
      <Button
        variant="secondary"
        className={compact ? "px-3 py-1.5" : undefined}
        loading={run.isPending}
        aria-haspopup="menu"
        aria-expanded={open}
        onClick={() => {
          const box = ref.current?.getBoundingClientRect();
          setToLeft(!!box && box.left + box.width / 2 > window.innerWidth / 2);
          setOpen(!open);
        }}
      >
        {!run.isPending && <Download className="size-4" aria-hidden />} Export
      </Button>
      {open && (
        <div role="menu" className={`absolute top-full ${toLeft ? "right-0" : "left-0"} z-20 mt-1 w-60 rounded-lg border border-border bg-surface p-1 shadow-lg`}>
          {FORMATS.map(({ format, label, hint, icon: Icon }) => (
            <button
              key={format}
              role="menuitem"
              onClick={() => {
                setOpen(false);
                run.mutate(format);
              }}
              className="flex w-full items-start gap-2.5 rounded-md px-3 py-2 text-left text-sm hover:bg-background"
            >
              <Icon className="mt-0.5 size-4 text-text-muted" aria-hidden />
              <span>
                <span className="block font-medium">{label}</span>
                <span className="block text-xs text-text-muted">{hint}</span>
              </span>
            </button>
          ))}
        </div>
      )}
      {run.isError && <p className="mt-1 max-w-64 text-xs text-danger">{run.error.message}</p>}
    </div>
  );
}
