import { api } from "@/lib/api";
import type {
  Integration,
  IntegrationResource,
  ProgressLiveStatus,
  Provider,
  StartupProgress,
} from "./types";

type Page<T> = { results: T[]; next_cursor: string | null };

export const listConnections = (startupId: string) =>
  api<Page<Integration>>("/integrations/connections", { query: { startup_id: startupId } }).then(
    (r) => r.results,
  );

export const startOAuth = (provider: Provider, startupId: string) =>
  api<{ authorize_url: string }>("/integrations/oauth/start", {
    method: "POST",
    body: { provider, startup_id: startupId },
  });

export const listResources = (integrationId: string) =>
  api<Page<IntegrationResource>>(`/integrations/connections/${integrationId}/resources`).then(
    (r) => r.results,
  );

export const setResources = (integrationId: string, resourceIds: string[]) =>
  api<Integration>(`/integrations/connections/${integrationId}/resources`, {
    method: "PUT",
    body: { resource_ids: resourceIds },
  });

export const syncConnection = (integrationId: string) =>
  api<{ status: string }>(`/integrations/connections/${integrationId}/sync`, {
    method: "POST",
  });

export const disconnectConnection = (integrationId: string) =>
  api<void>(`/integrations/connections/${integrationId}`, {
    method: "DELETE",
  });

export const getStartupProgress = (startupId: string) =>
  api<StartupProgress>(`/startups/${startupId}/progress`);

export const registerProgressLive = (startupId: string) =>
  api<ProgressLiveStatus>(`/startups/${startupId}/progress/live`);
