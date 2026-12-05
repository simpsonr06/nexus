"use client";

import {
  Activity,
  AlertOctagon,
  GitBranch,
  HeartPulse,
  LayoutDashboard,
  LogOut,
  Network,
  Rocket,
  Server,
  Settings,
} from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState, type ReactNode } from "react";
import { nexusApi } from "@/lib/api/client";
import {
  clearStoredSession,
  getStoredSession,
  subscribeSessionChange,
  type AuthSession,
} from "@/lib/auth/session";
import { cn } from "@/lib/utils";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";

const NAV_ITEMS = [
  { href: "/", label: "Overview", icon: LayoutDashboard },
  { href: "/services", label: "Services", icon: Server },
  { href: "/traces", label: "Trace Explorer", icon: Activity },
  { href: "/service-map", label: "Service Map", icon: Network },
  { href: "/deployments", label: "Deployments", icon: Rocket },
  { href: "/incidents", label: "Incidents", icon: AlertOctagon },
  { href: "/platform-health", label: "Platform Health", icon: HeartPulse },
  { href: "/settings", label: "Settings", icon: Settings },
];

export function AppShell({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const queryClient = useQueryClient();
  const isLoginRoute = pathname === "/login";

  const [mounted, setMounted] = useState(false);
  const [session, setSession] = useState<AuthSession | null>(null);

  useEffect(() => {
    setSession(getStoredSession());
    setMounted(true);
    return subscribeSessionChange(() => {
      setSession(getStoredSession());
    });
  }, []);

  useEffect(() => {
    if (mounted && !isLoginRoute && session === null) {
      router.replace("/login");
    }
  }, [mounted, isLoginRoute, session, router]);

  const healthQuery = useQuery({
    queryKey: ["api-health"],
    queryFn: ({ signal }) => nexusApi.getHealth(signal),
    refetchInterval: 30_000,
    enabled: !isLoginRoute,
  });

  if (isLoginRoute) {
    return <>{children}</>;
  }

  if (!mounted || session === null) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-background text-xs text-mutedForeground">
        Verifying session...
      </div>
    );
  }

  async function handleLogout() {
    if (session?.refreshToken) {
      try {
        await nexusApi.logout(session.refreshToken);
      } catch {
        // proceed with local session clear
      }
    }
    clearStoredSession();
    queryClient.clear();
    router.replace("/login");
  }

  return (
    <div className="flex min-h-screen bg-background text-foreground">
      <aside className="hidden w-60 shrink-0 flex-col border-r border-borderSubtle bg-surface md:flex">
        <div className="flex h-14 items-center gap-2.5 border-b border-borderSubtle px-5">
          <div className="flex h-7 w-7 items-center justify-center rounded-md border border-sky-500/40 bg-sky-500/15 text-sky-400">
            <GitBranch className="h-4 w-4" />
          </div>
          <div>
            <p className="text-sm font-semibold tracking-wide text-foreground">
              NEXUS
            </p>
            <p className="text-[10px] uppercase tracking-wider text-mutedForeground">
              Reliability Platform
            </p>
          </div>
        </div>

        <nav aria-label="Main navigation" className="flex-1 space-y-1 p-3">
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            const active =
              item.href === "/"
                ? pathname === "/"
                : pathname.startsWith(item.href);

            return (
              <Link
                key={item.href}
                href={item.href}
                className={cn(
                  "flex items-center gap-2.5 rounded-md border px-3 py-2 text-xs font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accentPrimary",
                  active
                    ? "border-borderStrong bg-surfaceElevated text-foreground"
                    : "border-transparent text-mutedForeground hover:bg-surfaceElevated/60 hover:text-foreground",
                )}
              >
                <Icon className="h-4 w-4 shrink-0" />
                <span>{item.label}</span>
              </Link>
            );
          })}
        </nav>

        <div className="space-y-3 border-t border-borderSubtle p-4 text-xs">
          <div className="flex items-center justify-between">
            <span className="truncate text-foreground">{session.user.email}</span>
            <Badge variant="info">{session.user.role}</Badge>
          </div>

          <div className="flex items-center justify-between">
            <span className="text-mutedForeground">API Status</span>
            {healthQuery.isLoading ? (
              <Badge variant="default">Checking</Badge>
            ) : healthQuery.isError ? (
              <Badge variant="danger">Offline</Badge>
            ) : (
              <Badge variant="success">Connected</Badge>
            )}
          </div>

          <Button
            type="button"
            size="sm"
            variant="secondary"
            className="w-full"
            onClick={handleLogout}
          >
            <LogOut className="h-3.5 w-3.5" />
            Sign Out
          </Button>
        </div>
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex h-14 items-center justify-between border-b border-borderSubtle bg-surface/80 px-4 backdrop-blur md:px-6">
          <div className="flex items-center gap-3 md:hidden">
            <span className="text-sm font-semibold">NEXUS</span>
          </div>
          <nav
            aria-label="Mobile navigation"
            className="flex items-center gap-2 overflow-x-auto md:hidden"
          >
            {NAV_ITEMS.map((item) => (
              <Link
                key={item.href}
                href={item.href}
                className={cn(
                  "whitespace-nowrap rounded px-2 py-1 text-xs",
                  pathname === item.href
                    ? "bg-surfaceElevated text-foreground"
                    : "text-mutedForeground",
                )}
              >
                {item.label}
              </Link>
            ))}
          </nav>
          <div className="hidden items-center gap-2 text-xs text-mutedForeground md:flex">
            <span>Observability &amp; Service Intelligence</span>
          </div>
          <div className="hidden items-center gap-2 md:flex">
            <Badge variant="info">v{healthQuery.data?.version ?? "0.1.0"}</Badge>
          </div>
        </header>

        <main className="flex-1 p-4 md:p-6">{children}</main>
      </div>
    </div>
  );
}
