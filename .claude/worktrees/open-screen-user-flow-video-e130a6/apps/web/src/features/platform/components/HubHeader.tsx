import { NavLink } from "react-router";
import { cn } from "@/lib/cn";
import { useUnreadCount } from "../hooks";

/** Title and the Inbox / Preferences tabs of the "Notifications & Preferences Hub" (v2_06). */
export function HubHeader() {
  const unread = useUnreadCount().data ?? 0;
  const tab = ({ isActive }: { isActive: boolean }) =>
    cn("rounded px-3 py-1.5 font-label text-label-md", isActive ? "bg-surface-card text-on-surface shadow-card" : "text-on-surface-muted hover:text-on-surface");
  return (
    <div className="flex flex-wrap items-center justify-between gap-gutter-md">
      <h1 className="font-headline text-headline-md text-on-surface">Notifications and preferences</h1>
      <nav aria-label="Notifications sections" className="flex gap-1 rounded bg-surface-muted p-1">
        <NavLink to="/notifications" end className={tab}>
          Inbox{unread > 0 ? ` (${unread > 99 ? "99+" : unread} unread)` : ""}
        </NavLink>
        <NavLink to="/notifications/preferences" className={tab}>
          Preferences
        </NavLink>
      </nav>
    </div>
  );
}
