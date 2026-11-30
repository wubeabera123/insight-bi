import { Sparkles } from "lucide-react";
import Link from "next/link";
import type { ReactNode } from "react";

import { ThemeSwitcher } from "@/components/theme-switcher";

export function AuthCard({
  title,
  subtitle,
  footer,
  children,
}: {
  title: string;
  subtitle: string;
  footer: { text: string; linkText: string; href: string };
  children: ReactNode;
}) {
  return (
    <main className="relative flex min-h-screen items-center justify-center px-4 py-12">
      <ThemeSwitcher className="absolute top-4 right-4 bg-surface shadow-sm" />
      <div className="w-full max-w-sm">
        <div className="mb-8 flex items-center justify-center gap-2 text-lg font-semibold">
          <span className="flex size-8 items-center justify-center rounded-lg bg-accent text-white">
            <Sparkles className="size-4" aria-hidden />
          </span>
          InsightBI
        </div>
        <div className="rounded-xl border border-border bg-surface p-6 shadow-sm">
          <h1 className="text-xl font-semibold">{title}</h1>
          <p className="mt-1 mb-6 text-sm text-text-secondary">{subtitle}</p>
          {children}
        </div>
        <p className="mt-6 text-center text-sm text-text-secondary">
          {footer.text}{" "}
          <Link href={footer.href} className="font-medium text-accent hover:underline">
            {footer.linkText}
          </Link>
        </p>
      </div>
    </main>
  );
}
