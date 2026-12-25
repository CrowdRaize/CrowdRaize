import { Menu, PanelLeftClose, PanelLeftOpen, X } from "lucide-react";
import { useEffect, useState } from "react";
import { NavLink, Outlet, useLocation } from "react-router";
import logo from "@/assets/crowdraise-logo-white.png";
import { cn } from "@/lib/cn";
import { ConfigProvider } from "@/features/platform/config-context";
import { AiBudgetBanner, OfflineBanner } from "@/features/platform/components/Banners";
import { NotificationBell } from "@/features/platform/components/NotificationBell";
import { UserMenu } from "@/features/platform/components/UserMenu";
import { useConfig } from "@/features/platform/hooks";
import { ConfigErrorPage } from "@/features/platform/pages/ErrorPages";
import { useAuthStore } from "@/stores/auth";
import { HeaderSearch } from "./HeaderSearch";
import { ROLE_LABEL, navFor, titleForPath } from "./nav";

/**
 * The signed-in layout from the Stitch dashboards: 260px deep-navy sidebar (a slide-over drawer below 1024px) and a 64px
 * white top bar with the notification bell and account menu. It renders only once `/config` has loaded, so every page
 * under it can rely on the public config (disclaimer texts, AI budget state).
 */
export function AppShell() {
  const me = useAuthStore((s) => s.me)!;
  const config = useConfig();
  const [drawer, setDrawer] = useState(false);
  const [collapsed, setCollapsed] = useState(false);
  const { pathname } = useLocation();

  useEffect(() => setDrawer(false), [pathname]);
  useEffect(() => {
    if (!drawer) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setDrawer(false);
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [drawer]);

  if (config.isPending) {
    return (
      <div role="status" className="flex min-h-screen items-center justify-center text-on-surface-muted">
        Loading workspace...
      </div>
    );
  }
  if (config.isError) return <ConfigErrorPage onRetry={() => config.refetch()} />;

  const items = navFor(me.role);
  const current = [...items].sort((a, b) => b.to.length - a.to.length).find((i) => pathname === i.to || pathname.startsWith(`${i.to}/`));

  return (
    <ConfigProvider value={config.data}>
      <div className="flex h-screen overflow-hidden">
        {drawer && <div className="fixed inset-0 z-30 bg-deep-navy/40 lg:hidden" onClick={() => setDrawer(false)} aria-hidden="true" />}
        <aside
          id="sidebar"
          className={cn(
            "fixed inset-y-0 left-0 z-40 flex w-[260px] shrink-0 flex-col justify-between bg-deep-navy p-gutter-lg text-on-navy transition-all duration-surface-enter lg:static lg:h-screen lg:translate-x-0",
            collapsed && "lg:w-[76px] lg:px-3",
            drawer ? "translate-x-0" : "-translate-x-full",
          )}
        >
          <div className="flex flex-col gap-gutter-lg">
            <div className={cn("flex items-center justify-between gap-2", collapsed && "lg:justify-center")}>
              <NavLink to="/app" aria-label="CrowdRaise home" className={cn("inline-flex shrink-0 items-center", collapsed && "lg:hidden")}>
                <img src={logo} alt="CrowdRaise" className="h-8 w-auto" />
              </NavLink>
              <button
                type="button"
                onClick={() => setCollapsed((v) => !v)}
                aria-label={collapsed ? "Expand sidebar" : "Minimize sidebar"}
                aria-expanded={!collapsed}
                title={collapsed ? "Expand sidebar" : "Minimize sidebar"}
                className="hidden rounded p-1.5 text-on-navy-muted transition-colors hover:bg-surface-navy-hover hover:text-on-navy lg:inline-flex"
              >
                {collapsed ? <PanelLeftOpen className="h-5 w-5" aria-hidden="true" /> : <PanelLeftClose className="h-5 w-5" aria-hidden="true" />}
              </button>
              <button type="button" onClick={() => setDrawer(false)} aria-label="Close menu" className="rounded p-1 text-on-navy-muted hover:text-on-navy lg:hidden">
                <X className="h-5 w-5" aria-hidden="true" />
              </button>
            </div>
            <nav aria-label={`${ROLE_LABEL[me.role]} navigation`} className="flex flex-col gap-1">
              {items.map(({ label, to, icon: Icon }) => {
                const active = current?.to === to && current.label === label;
                return (
                  <NavLink
                    key={`${to}-${label}`}
                    to={to}
                    end={to === "/app"}
                    aria-current={active ? "page" : undefined}
                    aria-label={collapsed ? label : undefined}
                    title={collapsed ? label : undefined}
                    className={cn(
                      "flex items-center gap-gutter-sm whitespace-nowrap rounded px-3 py-2.5 font-label text-label-lg transition-colors duration-state-change",
                      collapsed && "lg:justify-center lg:px-0",
                      active ? "bg-primary text-on-primary" : "text-on-navy-muted hover:bg-surface-navy-hover hover:text-on-navy",
                    )}
                  >
                    <Icon className="h-[18px] w-[18px] shrink-0" aria-hidden="true" />
                    <span className={cn(collapsed && "lg:hidden")}>{label}</span>
                  </NavLink>
                );
              })}
            </nav>
          </div>
          <div className={cn("flex flex-col gap-1 border-t border-surface-navy-hover pt-gutter-md", collapsed && "lg:hidden")}>
            <span className="font-label text-label-sm uppercase text-on-navy-muted">{ROLE_LABEL[me.role]} workspace</span>
            <span className="truncate text-body-sm text-on-navy">{me.full_name}</span>
          </div>
        </aside>

        <div className="flex min-w-0 flex-1 flex-col overflow-y-auto">
          <header className="flex min-h-16 items-center justify-between gap-gutter-sm border-b border-outline-variant bg-surface-card px-gutter-md py-2.5 lg:px-gutter-lg">
            <div className="flex min-w-0 flex-1 items-center gap-gutter-md">
              <button type="button" onClick={() => setDrawer(true)} aria-label="Open menu" aria-expanded={drawer} aria-controls="sidebar" className="flex h-10 w-10 items-center justify-center rounded text-on-surface-muted hover:bg-surface-muted lg:hidden">
                <Menu className="h-5 w-5" aria-hidden="true" />
              </button>
              {pathname === "/discover" && me.role === "investor" ? (
                <>
                  <h1 className="shrink-0 font-title text-title-md text-on-surface">Startup discovery</h1>
                  <div className="flex min-w-0 flex-1 justify-center">
                    <HeaderSearch target="discover" />
                  </div>
                </>
              ) : pathname === "/app" && (me.role === "founder" || me.role === "investor") ? (
                <div className="flex min-w-0 flex-1 justify-center">
                  <HeaderSearch target={me.role === "investor" ? "discover" : "deals"} />
                </div>
              ) : (
                <p className="font-title text-title-md text-on-surface">{current?.label ?? titleForPath(pathname)}</p>
              )}
            </div>
            <div className="flex items-center gap-gutter-sm">
              <NotificationBell />
              <UserMenu me={me} />
            </div>
          </header>
          <OfflineBanner />
          <AiBudgetBanner />
          <main className="mx-auto flex w-full min-w-0 max-w-[1320px] flex-1 flex-col gap-gutter-lg overflow-x-clip p-gutter-md lg:p-gutter-lg">
            <Outlet />
          </main>
          <footer className="border-t border-outline-variant px-gutter-lg py-gutter-md text-body-sm text-on-surface-muted">{config.data.texts.ai_info_disclaimer}</footer>
        </div>
      </div>
    </ConfigProvider>
  );
}
