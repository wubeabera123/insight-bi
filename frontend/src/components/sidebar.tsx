"use client";

import {
  Bell, BookA, ChartSpline, Database, History, LayoutDashboard, Lightbulb, LogOut, Mail, MessageSquareText, ScrollText, Users,
} from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";

import { Logo } from "@/components/logo";
import { ThemeSwitcher } from "@/components/theme-switcher";
import { useAuth } from "@/lib/auth";

const NAV = [
  { href: "/dashboard", label: "Dashboard", icon: LayoutDashboard },
  { href: "/ask", label: "Ask", icon: MessageSquareText },
  { href: "/insights", label: "Insights", icon: Lightbulb },
  { href: "/forecast", label: "Forecast", icon: ChartSpline },
  { href: "/datasets", label: "Datasets", icon: Database },
  { href: "/history", label: "History", icon: History },
  { href: "/reports", label: "Reports", icon: Mail },
  { href: "/alerts", label: "Alerts", icon: Bell },
  { href: "/glossary", label: "Glossary", icon: BookA },
  { href: "/team", label: "Team", icon: Users },
  { href: "/audit", label: "Audit log", icon: ScrollText, managersOnly: true },
];

export function Sidebar() {
  const pathname = usePathname();
  const { me, currentOrg, switchOrg, logout } = useAuth();

  return (
    <aside className="flex w-full shrink-0 flex-col border-b border-border bg-surface md:h-screen md:w-60 md:border-r md:border-b-0">
      <div className="flex items-center gap-2 px-5 py-4">
        <Logo size={32} />
        {/* On small screens the sidebar is a top bar: theme + logout live here. */}
        <div className="ml-auto flex items-center gap-1 md:hidden">
          <ThemeSwitcher />
          <button onClick={logout} aria-label="Log out" className="rounded-md p-1.5 text-text-secondary hover:bg-background hover:text-text">
            <LogOut className="size-4" aria-hidden />
          </button>
        </div>
      </div>

      {me && me.organizations.length > 1 ? (
        <div className="px-3 pb-3">
          <label className="sr-only" htmlFor="org">Organization</label>
          <select
            id="org"
            value={currentOrg?.id}
            onChange={(e) => switchOrg(e.target.value)}
            className="w-full rounded-lg border border-border bg-surface px-2 py-1.5 text-sm"
          >
            {me.organizations.map((o) => (
              <option key={o.id} value={o.id}>
                {o.name} ({o.role})
              </option>
            ))}
          </select>
        </div>
      ) : (
        currentOrg && <p className="truncate px-5 pb-3 text-sm text-text-secondary">{currentOrg.name}</p>
      )}

      <nav className="flex gap-1 overflow-x-auto px-3 pb-3 md:flex-1 md:flex-col md:overflow-visible">
        {NAV.filter((n) => !n.managersOnly || currentOrg?.role === "owner" || currentOrg?.role === "admin").map(({ href, label, icon: Icon }) => {
          const active = pathname.startsWith(href);
          return (
            <Link
              key={href}
              href={href}
              className={`flex items-center gap-2.5 rounded-lg px-3 py-2 text-sm font-medium whitespace-nowrap transition-colors ${
                active ? "bg-accent-soft text-accent" : "text-text-secondary hover:bg-background hover:text-text"
              }`}
            >
              <Icon className="size-4" aria-hidden />
              {label}
            </Link>
          );
        })}
      </nav>

      <div className="hidden border-t border-border p-3 md:block">
        <div className="mb-3 flex items-center justify-between px-2">
          <span className="text-xs text-text-muted">Theme</span>
          <ThemeSwitcher />
        </div>
        <p className="truncate px-2 text-sm font-medium">{me?.user.full_name}</p>
        <p className="truncate px-2 text-xs text-text-muted">{me?.user.email}</p>
        <button
          onClick={logout}
          className="mt-2 flex w-full items-center gap-2 rounded-lg px-2 py-1.5 text-sm text-text-secondary hover:bg-background hover:text-text"
        >
          <LogOut className="size-4" aria-hidden /> Log out
        </button>
      </div>
    </aside>
  );
}
