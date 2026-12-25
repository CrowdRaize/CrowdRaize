import { api } from "@/lib/api";
import type { Notification, Page, PreferenceRow, PublicConfig } from "./types";

// Verified against notifications/urls.py, notifications/views.py and platform/views.py.
export const getConfig = () => api<PublicConfig>("/config", { auth: false });

export const listNotifications = (p: { cursor?: string | null; limit?: number; unread?: boolean }) =>
  api<Page<Notification>>("/notifications", { query: { cursor: p.cursor ?? undefined, limit: p.limit ?? 20, unread: p.unread ? "true" : undefined } });

export const getUnreadCount = () => api<{ count: number }>("/notifications/unread-count").then((r) => r.count);

export const markRead = (id: string) => api<Notification>(`/notifications/${id}/read`, { method: "POST" });

export const markAllRead = () => api<{ updated: number }>("/notifications/read-all", { method: "POST" });

export const getPreferences = () => api<{ preferences: PreferenceRow[] }>("/notifications/preferences").then((r) => r.preferences);

/** PUT takes `{preferences:[{event_type,in_app,email,push}]}`; mandatory events must stay on (400 `preference_locked`). */
export const savePreferences = (rows: Array<Pick<PreferenceRow, "event_type" | "in_app" | "email" | "push">>) =>
  api<{ preferences: PreferenceRow[] }>("/notifications/preferences", { method: "PUT", body: { preferences: rows } }).then((r) => r.preferences);
