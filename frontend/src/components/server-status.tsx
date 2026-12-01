"use client";

import { Loader2 } from "lucide-react";
import { useEffect, useState } from "react";

import { API_URL } from "@/lib/api";

/**
 * Free hosting puts the backend to sleep when idle; the first request then takes ~1 min.
 * Pings /api/health and explains the wait instead of letting the page look broken.
 */
export function ServerStatus() {
  const [state, setState] = useState<"checking" | "slow" | "ready" | "down">("checking");

  useEffect(() => {
    let cancelled = false;
    const slowTimer = setTimeout(() => !cancelled && setState((s) => (s === "checking" ? "slow" : s)), 2500);
    const started = Date.now();

    async function ping() {
      while (!cancelled && Date.now() - started < 120_000) {
        try {
          const res = await fetch(`${API_URL}/api/health`, { cache: "no-store" });
          if (res.ok) {
            if (!cancelled) setState("ready");
            return;
          }
        } catch {
          /* still waking up */
        }
        await new Promise((r) => setTimeout(r, 3000));
      }
      if (!cancelled) setState("down");
    }
    ping();
    return () => {
      cancelled = true;
      clearTimeout(slowTimer);
    };
  }, []);

  if (state === "slow") {
    return (
      <div role="status" className="mb-4 flex gap-2 rounded-lg border border-info-border bg-accent-soft p-3 text-sm text-info-text">
        <Loader2 className="mt-0.5 size-4 shrink-0 animate-spin" aria-hidden />
        <span>Waking up the server… The free demo hosting sleeps when idle, so the first load can take up to a minute.</span>
      </div>
    );
  }
  if (state === "down") {
    return (
      <div role="alert" className="mb-4 rounded-lg border border-danger-border bg-danger-soft p-3 text-sm text-danger-text">
        The server isn&apos;t responding. Please try again in a few minutes.
      </div>
    );
  }
  return null;
}
