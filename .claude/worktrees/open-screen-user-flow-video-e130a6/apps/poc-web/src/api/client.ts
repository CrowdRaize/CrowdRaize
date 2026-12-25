import type {
  FlowRunResponse,
  SandboxRecord,
  SandboxState,
  SpecEnvelope,
} from "../types/spec";

export interface RuntimeErrorPayload {
  error: {
    code: string;
    message: string;
    details?: {
      fields?: Record<string, string[]>;
      step?: number;
      reason?: string;
      max?: number;
      retry_after?: number;
    };
  };
}

export class RuntimeApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly details: NonNullable<RuntimeErrorPayload["error"]["details"]>;

  constructor(
    status: number,
    code: string,
    message: string,
    details: NonNullable<RuntimeErrorPayload["error"]["details"]> = {},
  ) {
    super(message);
    this.name = "RuntimeApiError";
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

function withPreviewToken(path: string, previewToken: string | null): string {
  if (!previewToken) return path;
  const sep = path.includes("?") ? "&" : "?";
  return `${path}${sep}preview_token=${encodeURIComponent(previewToken)}`;
}

async function requestJson<T>(
  path: string,
  previewToken: string | null,
  init: RequestInit = {},
): Promise<T> {
  const url = withPreviewToken(path, previewToken);
  const headers = new Headers(init.headers);
  if (init.body !== undefined && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  const response = await fetch(url, {
    ...init,
    headers,
    credentials: "include",
  });

  if (response.status === 204) {
    return undefined as T;
  }

  const text = await response.text();
  let parsed: unknown = null;
  if (text) {
    try {
      parsed = JSON.parse(text);
    } catch {
      parsed = null;
    }
  }

  if (!response.ok) {
    const errObj = (parsed as RuntimeErrorPayload | null)?.error;
    throw new RuntimeApiError(
      response.status,
      errObj?.code ?? "unknown_error",
      errObj?.message ?? `Request failed (${response.status})`,
      errObj?.details ?? {},
    );
  }

  return parsed as T;
}

export function fetchSpec(
  pocId: string,
  previewToken: string | null,
): Promise<SpecEnvelope> {
  return requestJson<SpecEnvelope>(
    `/api/${encodeURIComponent(pocId)}/spec`,
    previewToken,
  );
}

export function fetchSandboxState(
  pocId: string,
  previewToken: string | null,
): Promise<SandboxState> {
  return requestJson<SandboxState>(
    `/api/${encodeURIComponent(pocId)}/sandbox/state`,
    previewToken,
  );
}

export function updateSandboxPersona(
  pocId: string,
  persona: string,
  previewToken: string | null,
): Promise<{ persona: string }> {
  return requestJson<{ persona: string }>(
    `/api/${encodeURIComponent(pocId)}/sandbox/persona`,
    previewToken,
    {
      method: "PUT",
      body: JSON.stringify({ persona }),
    },
  );
}

export function resetSandbox(
  pocId: string,
  previewToken: string | null,
): Promise<void> {
  return requestJson<void>(
    `/api/${encodeURIComponent(pocId)}/sandbox/reset`,
    previewToken,
    { method: "POST" },
  );
}

export function listEntityRecords(
  pocId: string,
  entity: string,
  previewToken: string | null,
): Promise<{ results: SandboxRecord[]; total: number }> {
  return requestJson<{ results: SandboxRecord[]; total: number }>(
    `/api/${encodeURIComponent(pocId)}/sandbox/${encodeURIComponent(entity)}`,
    previewToken,
  );
}

export function createEntityRecord(
  pocId: string,
  entity: string,
  values: Record<string, unknown>,
  previewToken: string | null,
): Promise<SandboxRecord> {
  return requestJson<SandboxRecord>(
    `/api/${encodeURIComponent(pocId)}/sandbox/${encodeURIComponent(entity)}`,
    previewToken,
    {
      method: "POST",
      body: JSON.stringify(values),
    },
  );
}

export function updateEntityRecord(
  pocId: string,
  entity: string,
  recordId: string,
  values: Record<string, unknown>,
  previewToken: string | null,
): Promise<SandboxRecord> {
  return requestJson<SandboxRecord>(
    `/api/${encodeURIComponent(pocId)}/sandbox/${encodeURIComponent(entity)}/${encodeURIComponent(recordId)}`,
    previewToken,
    {
      method: "PATCH",
      body: JSON.stringify(values),
    },
  );
}

export function runFlow(
  pocId: string,
  flowKey: string,
  payload: { inputs?: Record<string, unknown>; context?: Record<string, unknown> },
  previewToken: string | null,
): Promise<FlowRunResponse> {
  return requestJson<FlowRunResponse>(
    `/api/${encodeURIComponent(pocId)}/flows/${encodeURIComponent(flowKey)}/run`,
    previewToken,
    {
      method: "POST",
      body: JSON.stringify({
        inputs: payload.inputs ?? {},
        context: payload.context ?? {},
      }),
    },
  );
}

const FILE_REF_RE =
  /^file:([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})$/;

export function resolveAssetUrl(
  pocId: string,
  src: string | null | undefined,
): string | null {
  if (!src || typeof src !== "string") return null;
  const trimmed = src.trim();
  const fileMatch = FILE_REF_RE.exec(trimmed);
  if (fileMatch) {
    return `/api/${encodeURIComponent(pocId)}/assets/${fileMatch[1]}`;
  }
  if (trimmed.startsWith("https://")) {
    return trimmed;
  }
  return null;
}
