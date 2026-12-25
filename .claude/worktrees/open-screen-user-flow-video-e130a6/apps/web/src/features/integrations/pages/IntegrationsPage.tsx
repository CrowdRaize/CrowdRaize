import { AlertTriangle, CheckCircle2, Link2, Loader2, RefreshCw, ShieldCheck, Unlink, XCircle } from "lucide-react";
import { useEffect, useState } from "react";
import { Link, Navigate, useLocation, useParams, useSearchParams } from "react-router";
import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { ApiError } from "@/lib/api";
import { cn } from "@/lib/cn";
import { formatWhen } from "@/features/platform/format";
import { LoadError, Loading } from "@/features/startups/components/LoadState";
import {
  useConnections,
  useDisconnectConnection,
  useResources,
  useSetResources,
  useStartOAuth,
  useSyncConnection,
} from "../hooks";
import type { Integration, IntegrationStatus, Provider } from "../types";

const PROVIDERS: {
  id: Provider;
  name: string;
  blurb: string;
  resourceLabel: string;
}[] = [
  {
    id: "jira",
    name: "Jira",
    blurb: "Track active sprint completion, velocity, open issues, and blockers with read-only access.",
    resourceLabel: "Projects to sync",
  },
  {
    id: "notion",
    name: "Notion",
    blurb: "Surface page status counts and milestone notes from selected databases or pages.",
    resourceLabel: "Databases and pages to sync",
  },
];

const REASON_MESSAGES: Record<string, string> = {
  access_denied: "You cancelled the authorization request before granting access.",
  provider_unavailable: "The workspace provider could not be reached. Try again in a moment.",
  exchange_failed: "We couldn't complete the OAuth token exchange. Try connecting again.",
  not_allowed: "Only the active founder who owns this startup can connect integrations.",
  provider_error: "The workspace provider returned an error during authorization.",
  invalid_state: "Your authorization session expired or was already used. Start the connection again.",
};

function statusBadge(status: IntegrationStatus | "not_connected") {
  switch (status) {
    case "connected":
      return {
        label: "Connected",
        tone: "bg-success-container text-on-success-container",
        Icon: CheckCircle2,
      };
    case "error":
      return {
        label: "Needs attention",
        tone: "bg-error-container text-on-error-container",
        Icon: AlertTriangle,
      };
    case "revoked":
      return {
        label: "Disconnected",
        tone: "bg-surface-muted text-on-surface-muted",
        Icon: XCircle,
      };
    default:
      return {
        label: "Not connected",
        tone: "bg-surface-muted text-on-surface-muted",
        Icon: Link2,
      };
  }
}

function errorMessage(err: unknown): string {
  if (err instanceof ApiError) return err.message;
  if (err instanceof Error) return err.message;
  return "Something went wrong. Try again.";
}

function ProviderCard({
  startupId,
  meta,
  connection,
}: {
  startupId: string;
  meta: (typeof PROVIDERS)[number];
  connection: Integration | undefined;
}) {
  const isConnected = connection?.status === "connected";
  const effectiveStatus: IntegrationStatus | "not_connected" = connection ? connection.status : "not_connected";
  const badge = statusBadge(effectiveStatus);
  const BadgeIcon = badge.Icon;

  const startOAuth = useStartOAuth(startupId);
  const syncMut = useSyncConnection(startupId);
  const disconnectMut = useDisconnectConnection(startupId);
  const setResMut = useSetResources(startupId, connection?.id ?? "");

  const resourcesQ = useResources(connection?.id, isConnected);
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [dirty, setDirty] = useState(false);
  const [actionMsg, setActionMsg] = useState<{ tone: "success" | "error" | "info"; text: string } | null>(null);

  useEffect(() => {
    if (resourcesQ.data && !dirty) {
      setSelectedIds(resourcesQ.data.filter((r) => r.selected).map((r) => r.id));
    }
  }, [resourcesQ.data, dirty]);

  const handleConnect = async () => {
    setActionMsg(null);
    try {
      const res = await startOAuth.mutateAsync(meta.id);
      window.location.assign(res.authorize_url);
    } catch (e) {
      setActionMsg({ tone: "error", text: errorMessage(e) });
    }
  };

  const handleToggle = (resourceId: string, checked: boolean) => {
    setDirty(true);
    setActionMsg(null);
    setSelectedIds((prev) => (checked ? [...new Set([...prev, resourceId])] : prev.filter((id) => id !== resourceId)));
  };

  const handleSaveResources = async () => {
    if (!connection || selectedIds.length === 0) return;
    setActionMsg(null);
    try {
      await setResMut.mutateAsync(selectedIds);
      setDirty(false);
      setActionMsg({ tone: "success", text: `Saved ${selectedIds.length} ${selectedIds.length === 1 ? "resource" : "resources"} for ${meta.name}.` });
    } catch (e) {
      setActionMsg({ tone: "error", text: errorMessage(e) });
    }
  };

  const handleSync = async () => {
    if (!connection) return;
    setActionMsg(null);
    try {
      await syncMut.mutateAsync(connection.id);
      setActionMsg({ tone: "info", text: `${meta.name} sync queued. Progress will update shortly.` });
    } catch (e) {
      setActionMsg({ tone: "error", text: errorMessage(e) });
    }
  };

  const handleDisconnect = async () => {
    if (!connection) return;
    setActionMsg(null);
    try {
      await disconnectMut.mutateAsync(connection.id);
      setSelectedIds([]);
      setDirty(false);
      setActionMsg({ tone: "info", text: `${meta.name} disconnected.` });
    } catch (e) {
      setActionMsg({ tone: "error", text: errorMessage(e) });
    }
  };

  const hasSavedResources = (connection?.resources.length ?? 0) > 0;

  return (
    <article
      data-testid={`integration-card-${meta.id}`}
      className="flex flex-col justify-between gap-gutter-md rounded-md border border-outline-variant bg-surface-card p-gutter-lg shadow-card"
    >
      <div className="flex flex-col gap-gutter-md">
        <header className="flex flex-wrap items-start justify-between gap-gutter-sm">
          <div>
            <h2 className="font-headline text-headline-sm text-on-surface">{meta.name}</h2>
            {connection?.account_name && isConnected && (
              <p className="mt-0.5 font-label text-label-md text-on-surface-muted">
                Workspace: <span className="text-on-surface">{connection.account_name}</span>
              </p>
            )}
          </div>
          <span
            className={cn(
              "inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 font-label text-label-sm",
              badge.tone,
            )}
          >
            <BadgeIcon className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
            <span>{badge.label}</span>
          </span>
        </header>

        <p className="text-body-sm text-on-surface-muted">{meta.blurb}</p>

        {connection?.status === "error" && (
          <Alert tone="error" title="Connection needs attention">
            {connection.last_error || `The connection to ${meta.name} needs to be re-authorized before syncing can resume.`}
            {typeof connection.consecutive_failures === "number" && connection.consecutive_failures > 0 && (
              <span className="ml-1 tabular-nums">({connection.consecutive_failures} consecutive failures)</span>
            )}
          </Alert>
        )}

        {isConnected && connection?.last_error && (
          <Alert tone="warning" title="Last sync issue">
            {connection.last_error}
            {typeof connection.consecutive_failures === "number" && connection.consecutive_failures > 0 && (
              <span className="ml-1 tabular-nums">({connection.consecutive_failures} consecutive failures)</span>
            )}
          </Alert>
        )}

        {actionMsg && <Alert tone={actionMsg.tone}>{actionMsg.text}</Alert>}

        {isConnected && (
          <div className="flex flex-col gap-gutter-sm rounded border border-outline-variant bg-surface p-gutter-md">
            <div className="flex items-center justify-between gap-gutter-sm">
              <span className="font-label text-label-md text-on-surface">{meta.resourceLabel}</span>
              {resourcesQ.isFetching && !resourcesQ.isPending && (
                <span className="inline-flex items-center gap-1 text-body-sm text-on-surface-muted">
                  <Loader2 className="h-3.5 w-3.5 animate-spin motion-reduce:animate-none" aria-hidden="true" />
                  Refreshing
                </span>
              )}
            </div>

            {resourcesQ.isPending ? (
              <p className="inline-flex items-center gap-2 text-body-sm text-on-surface-muted">
                <Loader2 className="h-4 w-4 animate-spin motion-reduce:animate-none" aria-hidden="true" />
                Loading {meta.name} resources...
              </p>
            ) : resourcesQ.isError ? (
              <div className="flex flex-col gap-2 text-body-sm text-error">
                <p>{errorMessage(resourcesQ.error)}</p>
                <button
                  type="button"
                  onClick={() => void resourcesQ.refetch()}
                  className="w-fit font-label text-label-md text-primary underline"
                >
                  Retry loading resources
                </button>
              </div>
            ) : resourcesQ.data.length === 0 ? (
              <p className="text-body-sm text-on-surface-muted">
                No {meta.name} projects or pages were returned for this account.
              </p>
            ) : (
              <fieldset className="flex flex-col gap-2">
                <legend className="sr-only">{meta.resourceLabel}</legend>
                <div className="flex max-h-56 flex-col gap-1.5 overflow-y-auto pr-1">
                  {resourcesQ.data.map((r) => {
                    const checked = selectedIds.includes(r.id);
                    return (
                      <label
                        key={r.id}
                        className={cn(
                          "flex cursor-pointer items-center justify-between gap-2 rounded border px-3 py-2 text-body-sm transition-colors",
                          checked
                            ? "border-primary/40 bg-primary-container/50 text-on-surface"
                            : "border-outline-variant bg-surface-card text-on-surface hover:bg-surface-muted/50",
                        )}
                      >
                        <span className="flex items-center gap-2.5 min-w-0">
                          <input
                            type="checkbox"
                            checked={checked}
                            onChange={(e) => handleToggle(r.id, e.target.checked)}
                            className="h-4 w-4 rounded border-outline text-primary focus:ring-electric-blue"
                          />
                          <span className="truncate font-medium">{r.name}</span>
                        </span>
                        <span className="shrink-0 rounded bg-surface-muted px-2 py-0.5 font-mono text-label-sm text-on-surface-muted">
                          {r.type}
                        </span>
                      </label>
                    );
                  })}
                </div>
                <div className="mt-2 flex flex-wrap items-center justify-between gap-gutter-sm">
                  <span className="text-body-sm text-on-surface-muted tabular-nums">
                    {selectedIds.length} selected
                  </span>
                  <Button
                    variant="secondary"
                    className="w-auto min-h-[38px] px-gutter-md"
                    disabled={selectedIds.length === 0 || (!dirty && hasSavedResources)}
                    loading={setResMut.isPending}
                    loadingLabel="Saving..."
                    onClick={handleSaveResources}
                  >
                    Save selection
                  </Button>
                </div>
              </fieldset>
            )}

            <p className="border-t border-outline-variant pt-2 text-body-sm text-on-surface-muted tabular-nums">
              {connection.last_synced_at
                ? `Last synced ${formatWhen(connection.last_synced_at)}`
                : "Not synced yet — save a selection and click Sync now."}
            </p>
          </div>
        )}
      </div>

      <div className="flex flex-wrap items-center gap-gutter-sm border-t border-outline-variant pt-gutter-md">
        {!isConnected ? (
          <Button
            variant="primary"
            className="w-auto"
            loading={startOAuth.isPending}
            loadingLabel={`Connecting ${meta.name}...`}
            onClick={handleConnect}
          >
            {connection?.status === "error" ? `Reconnect ${meta.name}` : `Connect ${meta.name}`}
          </Button>
        ) : (
          <>
            <Button
              variant="primary"
              className="w-auto"
              disabled={!hasSavedResources}
              loading={syncMut.isPending}
              loadingLabel="Syncing..."
              onClick={handleSync}
              title={!hasSavedResources ? "Save at least one resource before syncing" : undefined}
            >
              <RefreshCw className="h-4 w-4" aria-hidden="true" />
              <span>Sync now</span>
            </Button>
            <Button
              variant="secondary"
              className="w-auto"
              loading={disconnectMut.isPending}
              loadingLabel="Disconnecting..."
              onClick={handleDisconnect}
            >
              <Unlink className="h-4 w-4" aria-hidden="true" />
              <span>Disconnect</span>
            </Button>
          </>
        )}
      </div>
    </article>
  );
}

export function IntegrationsPage() {
  const { id = "" } = useParams();
  const [searchParams] = useSearchParams();
  const connectionsQ = useConnections(id);

  const callbackStatus = searchParams.get("status");
  const callbackProvider = searchParams.get("provider");
  const callbackReason = searchParams.get("reason");
  const providerLabel = callbackProvider === "jira" ? "Jira" : callbackProvider === "notion" ? "Notion" : "Workspace";

  if (connectionsQ.isPending) return <Loading label="Loading workspace integrations..." />;
  if (connectionsQ.isError) {
    return (
      <LoadError
        error={connectionsQ.error}
        onRetry={() => void connectionsQ.refetch()}
        what="Workspace integrations"
      />
    );
  }

  const byProvider = new Map(connectionsQ.data.map((c) => [c.provider, c]));

  return (
    <div className="flex flex-col gap-gutter-lg">
      <div className="flex flex-wrap items-start justify-between gap-gutter-md rounded-md border border-outline-variant bg-surface-card p-gutter-lg shadow-card">
        <div className="max-w-2xl">
          <div className="inline-flex items-center gap-1.5 rounded-full bg-primary-container px-2.5 py-0.5 font-label text-label-sm text-on-primary-container">
            <ShieldCheck className="h-3.5 w-3.5" aria-hidden="true" />
            <span>Read-only workspace sync</span>
          </div>
          <h2 className="mt-2 font-headline text-headline-sm text-on-surface">Workspace integrations</h2>
          <p className="mt-1 text-body-sm text-on-surface-muted">
            Connect Jira and Notion so investors with a deal or contract can follow your sprint velocity, blockers, and
            milestone notes. CrowdRaise only requests read-only access.
          </p>
        </div>
        <Link
          to={`/startups/${id}/progress`}
          className="inline-flex min-h-[40px] items-center gap-1.5 rounded-md border border-primary px-gutter-md font-label text-label-md text-primary transition-colors hover:bg-primary hover:text-on-primary"
        >
          View workspace progress →
        </Link>
      </div>

      {callbackStatus === "connected" && (
        <Alert tone="success" title={`${providerLabel} connected`}>
          Your {providerLabel} workspace is linked. Select the projects or databases to sync below, then run your first
          sync.
        </Alert>
      )}

      {callbackStatus === "error" && (
        <Alert tone="error" title={`${providerLabel} connection failed`}>
          {REASON_MESSAGES[callbackReason ?? ""] ?? "We couldn't complete the workspace connection. Try again."}
        </Alert>
      )}

      <div className="grid grid-cols-1 gap-gutter-lg lg:grid-cols-2">
        {PROVIDERS.map((meta) => (
          <ProviderCard
            key={meta.id}
            startupId={id}
            meta={meta}
            connection={byProvider.get(meta.id)}
          />
        ))}
      </div>
    </div>
  );
}

/** Handles the backend OAuth redirect `/startups/:id/integrations/callback?...` and forwards to `/startups/:id/integrations?...`. */
export function IntegrationCallbackRedirect() {
  const { id = "" } = useParams();
  const { search } = useLocation();
  return <Navigate to={`/startups/${id}/integrations${search}`} replace />;
}
