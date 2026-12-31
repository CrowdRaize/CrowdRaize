import type { Page } from "@/features/platform/types";
import { api, apiStream } from "@/lib/api";
import type { ActionItem, Exchange, ItemStatus, MentorMessage } from "./types";

// Verified against mentor/api/urls.py and mentor/api/views.py.

/** Newest first. The conversation lives on the server only, so it is the same on every device. */
export const getHistory = (startupId: string, cursor: string | null) => api<Page<MentorMessage>>(`/mentor/${startupId}/history`, { query: { cursor, limit: 20 } });

/** `onText` gets the answer piece by piece; the promise resolves with the two stored messages. */
export const ask = (startupId: string, content: string, onText: (text: string) => void) =>
  apiStream<Exchange>(`/mentor/${startupId}/messages`, { method: "POST", body: { content } }, (event, data) => {
    if (event === "token") onText((data as { text: string }).text);
  });

/** Every item in every status: the chat needs the current status of the steps it shows, the side panel filters the rest. */
export async function getItems(startupId: string): Promise<ActionItem[]> {
  const items: ActionItem[] = [];
  let cursor: string | null = null;
  do {
    const page: Page<ActionItem> = await api(`/mentor/${startupId}/action-items`, { query: { status: "all", limit: 100, cursor } });
    items.push(...page.results);
    cursor = page.next_cursor;
  } while (cursor);
  return items;
}

export const setItemStatus = (startupId: string, itemId: string, status: ItemStatus) => api<ActionItem>(`/mentor/${startupId}/action-items/${itemId}`, { method: "PATCH", body: { status } });
