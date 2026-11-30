"use client";

import { useRouter } from "next/navigation";
import { useEffect } from "react";

import { Sidebar } from "@/components/sidebar";
import { Spinner } from "@/components/ui";
import { useAuth } from "@/lib/auth";

// Every page inside (app)/ requires login. The folder name in parentheses
// groups routes without adding "/app" to the URL.
export default function AppLayout({ children }: { children: React.ReactNode }) {
  const router = useRouter();
  const { ready, token, me } = useAuth();

  useEffect(() => {
    if (ready && !token) router.replace("/login");
  }, [ready, token, router]);

  if (!ready || !token || !me) {
    return (
      <div className="flex min-h-screen items-center justify-center">
        <Spinner label="Loading…" />
      </div>
    );
  }

  return (
    <div className="flex min-h-screen flex-col md:flex-row">
      {/* self-start: a stretched flex child is as tall as the page and can't stick. */}
      <div className="md:sticky md:top-0 md:self-start">
        <Sidebar />
      </div>
      <main className="min-w-0 flex-1 px-4 py-6 md:px-8 md:py-8">
        <div className="mx-auto max-w-6xl">{children}</div>
      </main>
    </div>
  );
}
