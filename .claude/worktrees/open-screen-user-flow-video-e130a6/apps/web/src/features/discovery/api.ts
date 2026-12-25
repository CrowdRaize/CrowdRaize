import { api } from "@/lib/api";
import type { Feed, MatchingPreferences, PreferencesInput } from "./types";

export const getFeed = (cursor: string | null, excludeEngaged: boolean) =>
  api<Feed>("/matching/feed", { query: { cursor: cursor ?? undefined, limit: 20, exclude_engaged: excludeEngaged } });
export const getPreferences = () => api<MatchingPreferences>("/matching/preferences");
/** The API wants every field on each save (it is a full replace). */
export const savePreferences = (body: PreferencesInput) => api<MatchingPreferences>("/matching/preferences", { method: "PUT", body });
