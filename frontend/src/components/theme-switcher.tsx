"use client";

import { Monitor, Moon, Sun } from "lucide-react";

import { type ThemeMode, useTheme } from "@/lib/theme";

const OPTIONS: { mode: ThemeMode; label: string; icon: typeof Sun }[] = [
  { mode: "light", label: "Light", icon: Sun },
  { mode: "dark", label: "Dark", icon: Moon },
  { mode: "system", label: "System", icon: Monitor },
];

/** Light / Dark / System segmented control. */
export function ThemeSwitcher({ className = "" }: { className?: string }) {
  const { mode, setMode } = useTheme();
  return (
    <div role="group" aria-label="Color theme" className={`inline-flex rounded-lg border border-border bg-background p-0.5 ${className}`}>
      {OPTIONS.map(({ mode: m, label, icon: Icon }) => (
        <button
          key={m}
          type="button"
          onClick={() => setMode(m)}
          aria-pressed={mode === m}
          title={`${label} theme`}
          className={`flex items-center justify-center rounded-md p-1.5 transition-colors ${
            mode === m ? "bg-accent-soft text-accent" : "text-text-muted hover:text-text"
          }`}
        >
          <Icon className="size-4" aria-hidden />
          <span className="sr-only">{label}</span>
        </button>
      ))}
    </div>
  );
}
