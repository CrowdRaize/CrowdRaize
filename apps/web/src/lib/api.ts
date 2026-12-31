import { API_BASE_URL } from "@/lib/env";
import { useAuthStore } from "@/stores/auth";

/** The backend error envelope: { error: { code, message, details, request_id } }. */
export class ApiError extends Error {
  status: number;
  code: string;
  details: Record<string, unknown>;
  fieldErrors: Record<string, string[]>;
  requestId: string | null;
  retryAfterS: number | null;

  constructor(init: {
    status: number;
    code: string;
    message: string;
    details?: Record<string, unknown>;
    requestId?: string | null;
    retryAfterS?: number | null;
  }) {
    super(init.message);
    this.name = "ApiError";
    this.status = init.status;
    this.code = init.code;
    this.details = init.details ?? {};
    const fields = this.details.fields;
    this.fieldErrors = fields && typeof fields === "object" ? (fields as Record<string, string[]>) : {};
    this.requestId = init.requestId ?? null;
    this.retryAfterS = init.retryAfterS ?? null;
  }
}

/** 401 codes where one refresh-and-retry makes sense (`token_expired` is the normal case after 15 minutes). */
const REFRESHABLE = new Set(["token_expired", "unauthenticated", "token_revoked"]);
const GENERIC = "Something went wrong on our side. Try again.";

type Options = {
  method?: "GET" | "POST" | "PUT" | "PATCH" | "DELETE";
  body?: unknown;
  query?: Record<string, string | number | boolean | undefined | null>;
  /** Send the access token when we have one (default true). Public calls pass false. */
  auth?: boolean;
  signal?: AbortSignal;
  /** Sent as `Idempotency-Key`. Required by contract and dispute writes; a retry of the same action reuses the same key. */
  idempotencyKey?: string;
};

/** Hooks wired by the session module so this file does not import it (avoids a cycle). */
export const sessionHooks: { refresh: () => Promise<boolean>; onLost: () => void } = {
  refresh: async () => false,
  onLost: () => useAuthStore.getState().clear(),
};

let refreshing: Promise<boolean> | null = null;
/** All concurrent 401s share one refresh: the refresh token rotates, so a second call would trip reuse detection. */
export function refreshOnce(): Promise<boolean> {
  refreshing ??= sessionHooks.refresh().finally(() => {
    refreshing = null;
  });
  return refreshing;
}

export function buildUrl(path: string, query?: Options["query"]): string {
  const url = `${API_BASE_URL}/api/v1${path.startsWith("/") ? path : `/${path}`}`;
  if (!query) return url;
  const qs = new URLSearchParams();
  for (const [k, v] of Object.entries(query)) if (v !== undefined && v !== null) qs.set(k, String(v));
  const s = qs.toString();
  return s ? `${url}?${s}` : url;
}

async function toError(res: Response, requestId: string): Promise<ApiError> {
  const rid = res.headers.get("X-Request-ID") ?? requestId;
  const header = Number(res.headers.get("Retry-After"));
  let retryAfterS = Number.isFinite(header) && header > 0 ? header : null;
  try {
    const body = (await res.json()) as { error?: { code?: string; message?: string; details?: Record<string, unknown> } };
    if (body.error?.code) {
      const details = body.error.details ?? {};
      if (retryAfterS === null) {
        const d = details.retry_after_s ?? details.retry_after;
        if (typeof d === "number") retryAfterS = d;
      }
      return new ApiError({
        status: res.status,
        code: body.error.code,
        message: body.error.message ?? GENERIC,
        details,
        requestId: rid,
        retryAfterS,
      });
    }
  } catch {
    /* not JSON: fall through */
  }
  return new ApiError({
    status: res.status,
    code: res.status >= 500 ? "internal_error" : "unexpected_response",
    message: GENERIC,
    requestId: rid,
    retryAfterS,
  });
}

/** Sends the request, refreshing an expired session once. Resolves with a successful response or throws `ApiError`. */
async function send(path: string, opts: Options, accept: string, retried = false): Promise<Response> {
  const requestId = crypto.randomUUID();
  const token = useAuthStore.getState().accessToken;
  const useAuth = opts.auth !== false;
  const headers: Record<string, string> = { Accept: accept, "X-Client": "web", "X-Request-ID": requestId };
  if (useAuth && token) headers.Authorization = `Bearer ${token}`;
  if (opts.idempotencyKey) headers["Idempotency-Key"] = opts.idempotencyKey;
  let body: string | undefined;
  if (opts.body !== undefined) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(opts.body);
  }

  let res: Response;
  try {
    res = await fetch(buildUrl(path, opts.query), {
      method: opts.method ?? "GET",
      headers,
      body,
      signal: opts.signal,
      credentials: "include",
    });
  } catch (e) {
    if (opts.signal?.aborted) throw e;
    throw networkError(requestId);
  }
  if (res.ok) return res;

  const err = await toError(res, requestId);
  if (res.status === 401 && useAuth && token && !retried && REFRESHABLE.has(err.code)) {
    if (await refreshOnce()) return send(path, opts, accept, true);
    sessionHooks.onLost();
  }
  throw err;
}

const networkError = (requestId: string | null) =>
  new ApiError({
    status: 0,
    code: "network_error",
    message: "We couldn't reach CrowdRaise. Check your connection and try again.",
    requestId,
  });

/**
 * Calls `/api/v1{path}`. `credentials: "include"` is always on: the refresh cookie (`cr_refresh`, path `/api/v1/auth`)
 * is only stored and sent when it is. The access token is read from memory and never persisted.
 */
export async function api<T>(path: string, opts: Options = {}): Promise<T> {
  const res = await send(path, opts, "application/json");
  if (res.status === 204) return undefined as T;
  const text = await res.text();
  return (text ? JSON.parse(text) : undefined) as T;
}

/**
 * Same call with `Accept: text/event-stream`. `onEvent` gets each server-sent event before `done`; the promise resolves
 * with the data of `done`. A server that answers with plain JSON instead resolves with that body.
 */
export async function apiStream<T>(path: string, opts: Options, onEvent: (event: string, data: unknown) => void): Promise<T> {
  const res = await send(path, opts, "text/event-stream");
  if (!res.body || !(res.headers.get("Content-Type") ?? "").includes("text/event-stream")) return (await res.json()) as T;
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    let chunk: ReadableStreamReadResult<Uint8Array>;
    try {
      chunk = await reader.read();
    } catch (e) {
      if (opts.signal?.aborted) throw e;
      break;
    }
    if (chunk.done) break;
    buffer += decoder.decode(chunk.value, { stream: true });
    const frames = buffer.split("\n\n");
    buffer = frames.pop() ?? "";
    for (const frame of frames) {
      let event = "message";
      const data: string[] = [];
      for (const line of frame.split("\n")) {
        if (line.startsWith("event:")) event = line.slice(6).trim();
        else if (line.startsWith("data:")) data.push(line.slice(5).trimStart());
      }
      if (!data.length) continue;
      const parsed = JSON.parse(data.join("\n")) as unknown;
      if (event === "done") return parsed as T;
      onEvent(event, parsed);
    }
  }
  throw networkError(res.headers.get("X-Request-ID")); // the stream ended before `done`
}
