import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router";
import { AlertTriangle, Menu, X } from "lucide-react";
import {
  createEntityRecord,
  fetchSandboxState,
  fetchSpec,
  listEntityRecords,
  resetSandbox,
  resolveAssetUrl,
  runFlow,
  RuntimeApiError,
  updateEntityRecord,
  updateSandboxPersona,
} from "../api/client";
import { DemoBanner } from "../components/DemoBanner";
import { FlowInputsModal } from "../components/FlowInputsModal";
import { PagesRenderer } from "../components/PagesRenderer";
import { ToastStack, type ToastItem } from "../components/ToastStack";
import type {
  EntitySpec,
  FlowEffect,
  FlowSpec,
  PocSpec,
  SandboxRecord,
  SandboxState,
  SpecEnvelope,
} from "../types/spec";
import {
  extractFlowInputKeys,
  formatMoney,
  getSafeAccentColor,
  sanitizeSvgMarkup,
} from "../utils/format";

export function PocApp() {
  const { pocId = "", pageKey, recordId } = useParams();
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  const previewToken = searchParams.get("preview_token");

  const [envelope, setEnvelope] = useState<SpecEnvelope | null>(null);
  const [sandboxState, setSandboxState] = useState<SandboxState | null>(null);
  const [recordsByEntity, setRecordsByEntity] = useState<
    Record<string, SandboxRecord[]>
  >({});
  const [loading, setLoading] = useState(true);
  const [errorState, setErrorState] = useState<{
    code: string;
    message: string;
  } | null>(null);

  const [resetting, setResetting] = useState(false);
  const [runningFlowKey, setRunningFlowKey] = useState<string | null>(null);
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const [toasts, setToasts] = useState<ToastItem[]>([]);
  const [pendingFlowModal, setPendingFlowModal] = useState<{
    flow: FlowSpec;
    inputKeys: string[];
    context?: Record<string, unknown>;
  } | null>(null);

  const lastPageLoadRef = useRef<string | null>(null);

  const pushToast = useCallback(
    (level: ToastItem["level"], message: string, detail?: string) => {
      const id = `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
      setToasts((prev) => [...prev, { id, level, message, detail }]);
      window.setTimeout(() => {
        setToasts((prev) => prev.filter((t) => t.id !== id));
      }, 5000);
    },
    [],
  );

  const loadAllEntityRecords = useCallback(
    async (spec: PocSpec, targetPocId: string, token: string | null) => {
      const entries = await Promise.all(
        spec.entities.map(async (ent) => {
          try {
            const res = await listEntityRecords(targetPocId, ent.key, token);
            return [ent.key, res.results] as const;
          } catch {
            return [ent.key, spec.sample_data[ent.key] ?? []] as const;
          }
        }),
      );
      setRecordsByEntity(Object.fromEntries(entries));
    },
    [],
  );

  const loadInitial = useCallback(async () => {
    if (!pocId) {
      setErrorState({
        code: "poc_not_available",
        message: "This demo is not available.",
      });
      setLoading(false);
      return;
    }

    setLoading(true);
    setErrorState(null);
    try {
      const specEnv = await fetchSpec(pocId, previewToken);
      setEnvelope(specEnv);
      document.title = `${specEnv.spec.branding.product_name} — CrowdRaise Demo`;

      const [stateRes] = await Promise.all([
        fetchSandboxState(pocId, previewToken),
        loadAllEntityRecords(specEnv.spec, pocId, previewToken),
      ]);
      setSandboxState(stateRes);
    } catch (err) {
      if (err instanceof RuntimeApiError) {
        setErrorState({ code: err.code, message: err.message });
      } else {
        setErrorState({
          code: "network_error",
          message: "Unable to load this demo right now.",
        });
      }
    } finally {
      setLoading(false);
    }
  }, [pocId, previewToken, loadAllEntityRecords]);

  useEffect(() => {
    lastPageLoadRef.current = null;
    void loadInitial();
  }, [loadInitial]);

  const spec = envelope?.spec ?? null;

  const entitiesByKey = useMemo<Record<string, EntitySpec>>(() => {
    if (!spec) return {};
    return Object.fromEntries(spec.entities.map((e) => [e.key, e]));
  }, [spec]);

  const activePersonaKey = useMemo(() => {
    if (sandboxState?.persona) return sandboxState.persona;
    return spec?.personas[0]?.key ?? null;
  }, [sandboxState?.persona, spec?.personas]);

  const navPages = useMemo(() => {
    if (!spec) return [];
    return spec.pages
      .filter((p) => {
        if (!p.nav.show) return false;
        if (p.visible_to && p.visible_to.length > 0 && activePersonaKey) {
          return p.visible_to.includes(activePersonaKey);
        }
        return true;
      })
      .sort((a, b) => a.nav.order - b.nav.order);
  }, [spec, activePersonaKey]);

  const activePage = useMemo(() => {
    if (!spec || spec.pages.length === 0) return null;
    if (pageKey) {
      const found = spec.pages.find((p) => p.key === pageKey);
      if (found) return found;
    }
    return navPages[0] ?? spec.pages[0];
  }, [spec, pageKey, navPages]);

  const navigateToPage = useCallback(
    (nextPageKey: string, nextRecordId?: string) => {
      const base = nextRecordId
        ? `/${encodeURIComponent(pocId)}/${encodeURIComponent(nextPageKey)}/${encodeURIComponent(nextRecordId)}`
        : `/${encodeURIComponent(pocId)}/${encodeURIComponent(nextPageKey)}`;
      const qs = previewToken
        ? `?preview_token=${encodeURIComponent(previewToken)}`
        : "";
      setMobileMenuOpen(false);
      navigate(`${base}${qs}`);
    },
    [pocId, previewToken, navigate],
  );

  const applyFlowEffects = useCallback(
    async (effects: FlowEffect[]) => {
      for (const effect of effects) {
        switch (effect.type) {
          case "navigate":
            navigateToPage(effect.page);
            break;
          case "toast":
            pushToast(effect.level, effect.message);
            break;
          case "record_created":
            setRecordsByEntity((prev) => ({
              ...prev,
              [effect.entity]: [...(prev[effect.entity] ?? []), effect.record],
            }));
            break;
          case "record_updated":
            setRecordsByEntity((prev) => ({
              ...prev,
              [effect.entity]: (prev[effect.entity] ?? []).map((r) =>
                r.id === effect.record.id ? effect.record : r,
              ),
            }));
            break;
          case "payment_simulated":
            pushToast(
              "payment",
              `Payment simulated: ${effect.label}`,
              formatMoney(effect.amount, effect.currency),
            );
            break;
          case "persona_changed":
            setSandboxState((prev) =>
              prev
                ? { ...prev, persona: effect.persona }
                : {
                    persona: effect.persona,
                    changed_records: 0,
                    max_changed_records: 500,
                  },
            );
            break;
        }
      }
      try {
        const updatedState = await fetchSandboxState(pocId, previewToken);
        setSandboxState(updatedState);
      } catch {
        // Non-fatal; state counter will sync on next action
      }
    },
    [navigateToPage, pushToast, pocId, previewToken],
  );

  const executeFlow = useCallback(
    async (
      flowKey: string,
      opts?: {
        inputs?: Record<string, unknown>;
        context?: Record<string, unknown>;
      },
    ) => {
      if (!spec) return;
      const flow = spec.flows.find((f) => f.key === flowKey);
      if (flow && opts?.inputs === undefined) {
        const neededInputs = extractFlowInputKeys(flow);
        if (neededInputs.length > 0) {
          setPendingFlowModal({
            flow,
            inputKeys: neededInputs,
            context: opts?.context,
          });
          return;
        }
      }

      setRunningFlowKey(flowKey);
      try {
        const res = await runFlow(
          pocId,
          flowKey,
          { inputs: opts?.inputs ?? {}, context: opts?.context ?? {} },
          previewToken,
        );
        await applyFlowEffects(res.effects);
      } catch (err) {
        if (err instanceof RuntimeApiError) {
          if (err.code === "flow_failed") {
            const stepText =
              err.details.step !== undefined ? ` (step ${err.details.step})` : "";
            pushToast(
              "error",
              err.details.reason ?? err.message,
              `Flow "${flowKey}" failed${stepText}`,
            );
          } else {
            pushToast("error", err.message);
          }
        } else {
          pushToast("error", "Unable to run action right now.");
        }
        throw err;
      } finally {
        setRunningFlowKey(null);
      }
    },
    [spec, pocId, previewToken, applyFlowEffects, pushToast],
  );

  // Trigger page_load flows once per page visit
  useEffect(() => {
    if (!spec || !activePage) return;
    const visitKey = `${pocId}:${activePage.key}`;
    if (lastPageLoadRef.current === visitKey) return;
    lastPageLoadRef.current = visitKey;

    const loadFlow = spec.flows.find(
      (f) => f.trigger.type === "page_load" && f.trigger.page === activePage.key,
    );
    if (loadFlow) {
      void executeFlow(loadFlow.key, {
        context: recordId ? { record_id: recordId } : {},
      }).catch(() => {
        // Toast already shown by executeFlow
      });
    }
  }, [spec, activePage, pocId, recordId, executeFlow]);

  const handlePersonaChange = async (personaKey: string) => {
    try {
      const res = await updateSandboxPersona(pocId, personaKey, previewToken);
      setSandboxState((prev) =>
        prev
          ? { ...prev, persona: res.persona }
          : {
              persona: res.persona,
              changed_records: 0,
              max_changed_records: 500,
            },
      );
      const pObj = spec?.personas.find((p) => p.key === personaKey);
      pushToast(
        "info",
        `Switched persona to ${pObj ? `${pObj.name} (${pObj.role_label})` : personaKey}`,
      );
    } catch (err) {
      pushToast(
        "error",
        err instanceof RuntimeApiError ? err.message : "Failed to switch persona.",
      );
    }
  };

  const handleReset = async () => {
    if (!spec) return;
    setResetting(true);
    try {
      await resetSandbox(pocId, previewToken);
      const [freshState] = await Promise.all([
        fetchSandboxState(pocId, previewToken),
        loadAllEntityRecords(spec, pocId, previewToken),
      ]);
      setSandboxState(freshState);
      pushToast("success", "Demo reset to initial sample data.");
    } catch (err) {
      pushToast(
        "error",
        err instanceof RuntimeApiError ? err.message : "Failed to reset demo.",
      );
    } finally {
      setResetting(false);
    }
  };

  const handleCreateRecord = async (
    entityKey: string,
    values: Record<string, unknown>,
  ) => {
    const created = await createEntityRecord(
      pocId,
      entityKey,
      values,
      previewToken,
    );
    setRecordsByEntity((prev) => ({
      ...prev,
      [entityKey]: [...(prev[entityKey] ?? []), created],
    }));
    const freshState = await fetchSandboxState(pocId, previewToken);
    setSandboxState(freshState);
    pushToast("success", `Created ${entitiesByKey[entityKey]?.label ?? entityKey}.`);
  };

  const handleUpdateRecord = async (
    entityKey: string,
    targetRecordId: string,
    values: Record<string, unknown>,
  ) => {
    const updated = await updateEntityRecord(
      pocId,
      entityKey,
      targetRecordId,
      values,
      previewToken,
    );
    setRecordsByEntity((prev) => ({
      ...prev,
      [entityKey]: (prev[entityKey] ?? []).map((r) =>
        r.id === updated.id ? updated : r,
      ),
    }));
    const freshState = await fetchSandboxState(pocId, previewToken);
    setSandboxState(freshState);
    pushToast("success", `Updated ${entitiesByKey[entityKey]?.label ?? entityKey}.`);
  };

  if (loading) {
    return (
      <div className="min-h-screen bg-main-background flex flex-col">
        <DemoBanner preview={Boolean(previewToken)} />
        <div className="flex-1 flex items-center justify-center p-8">
          <div className="rounded-md border border-outline-variant bg-white px-6 py-5 shadow-card text-sm font-medium text-on-surface-muted">
            Loading interactive demo...
          </div>
        </div>
      </div>
    );
  }

  if (errorState || !spec || !activePage) {
    return (
      <div className="min-h-screen bg-main-background flex flex-col">
        <DemoBanner preview={Boolean(previewToken)} />
        <main className="flex-1 flex items-center justify-center p-6">
          <div className="max-w-md w-full rounded-md border border-outline-variant bg-white p-8 shadow-card text-center space-y-3">
            <div className="mx-auto h-11 w-11 rounded-full bg-warning-container text-on-warning-container flex items-center justify-center">
              <AlertTriangle className="h-5 w-5" aria-hidden="true" />
            </div>
            <h1 className="font-display text-xl font-bold text-deep-navy">
              This demo is not available.
            </h1>
            <p className="text-sm text-on-surface-muted">
              {errorState?.code === "poc_not_available"
                ? "It may have been unpublished, expired, or the preview link is no longer valid."
                : (errorState?.message ?? "Please try again later.")}
            </p>
          </div>
        </main>
      </div>
    );
  }

  const safeAccent = getSafeAccentColor(spec.branding.colors.primary);
  const logoImageUrl =
    spec.branding.logo.kind === "image"
      ? resolveAssetUrl(pocId, spec.branding.logo.ref)
      : null;

  const activeEntityRecords = activePage.entity
    ? (recordsByEntity[activePage.entity] ?? [])
    : [];
  const contextRecord =
    (recordId
      ? activeEntityRecords.find((r) => r.id === recordId)
      : undefined) ?? activeEntityRecords[0];

  return (
    <div
      className="min-h-screen bg-main-background flex flex-col"
      style={{ "--poc-accent": safeAccent } as React.CSSProperties}
    >
      <DemoBanner
        aiGenerated={envelope?.ai_generated}
        preview={envelope?.preview}
        personas={spec.personas}
        sandboxState={sandboxState}
        activePersonaKey={activePersonaKey}
        onPersonaChange={handlePersonaChange}
        onReset={handleReset}
        resetting={resetting}
      />

      <header className="bg-white border-b border-outline-variant sticky top-0 z-30">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 h-16 flex items-center justify-between gap-4">
          <button
            type="button"
            onClick={() => navigateToPage(navPages[0]?.key ?? spec.pages[0].key)}
            className="flex items-center gap-3 text-left focus:outline-none focus:ring-2 focus:ring-electric-blue rounded"
          >
            {spec.branding.logo.kind === "svg" ? (
              <span
                className="h-9 w-9 shrink-0 rounded overflow-hidden flex items-center justify-center"
                dangerouslySetInnerHTML={{
                  __html: sanitizeSvgMarkup(spec.branding.logo.svg),
                }}
              />
            ) : logoImageUrl ? (
              <img
                src={logoImageUrl}
                alt={spec.branding.product_name}
                className="h-9 w-9 rounded object-cover border border-outline-variant shrink-0"
              />
            ) : (
              <span
                className="h-9 w-9 rounded flex items-center justify-center text-sm font-extrabold text-white shrink-0"
                style={{ backgroundColor: safeAccent }}
              >
                {spec.branding.product_name.slice(0, 2).toUpperCase()}
              </span>
            )}
            <div>
              <span className="font-display text-lg font-extrabold text-deep-navy block leading-tight">
                {spec.branding.product_name}
              </span>
              {spec.branding.tagline ? (
                <span className="text-xs text-on-surface-muted hidden sm:block truncate max-w-xs">
                  {spec.branding.tagline}
                </span>
              ) : null}
            </div>
          </button>

          <nav aria-label="Primary navigation" className="hidden md:flex items-center gap-1">
            {navPages.map((p) => {
              const isActive = p.key === activePage.key;
              return (
                <button
                  key={p.key}
                  type="button"
                  onClick={() => navigateToPage(p.key)}
                  aria-current={isActive ? "page" : undefined}
                  className={`rounded px-3 py-1.5 text-sm font-semibold transition-colors focus:outline-none focus:ring-2 focus:ring-electric-blue ${
                    isActive
                      ? "bg-primary-container text-on-primary-container"
                      : "text-on-surface-muted hover:bg-surface-muted hover:text-deep-navy"
                  }`}
                >
                  {p.title}
                </button>
              );
            })}
          </nav>

          <button
            type="button"
            onClick={() => setMobileMenuOpen((v) => !v)}
            aria-label={mobileMenuOpen ? "Close navigation menu" : "Open navigation menu"}
            aria-expanded={mobileMenuOpen}
            className="md:hidden rounded p-2 text-dark-text hover:bg-surface-muted focus:outline-none focus:ring-2 focus:ring-electric-blue"
          >
            {mobileMenuOpen ? (
              <X className="h-5 w-5" aria-hidden="true" />
            ) : (
              <Menu className="h-5 w-5" aria-hidden="true" />
            )}
          </button>
        </div>

        {mobileMenuOpen ? (
          <nav
            aria-label="Mobile navigation"
            className="md:hidden border-t border-outline-variant bg-white px-4 py-3 flex flex-col gap-1"
          >
            {navPages.map((p) => {
              const isActive = p.key === activePage.key;
              return (
                <button
                  key={p.key}
                  type="button"
                  onClick={() => navigateToPage(p.key)}
                  className={`rounded px-3 py-2 text-left text-sm font-semibold ${
                    isActive
                      ? "bg-primary-container text-on-primary-container"
                      : "text-dark-text hover:bg-surface-muted"
                  }`}
                >
                  {p.title}
                </button>
              );
            })}
          </nav>
        ) : null}
      </header>

      <main className="flex-1 max-w-7xl w-full mx-auto px-4 sm:px-6 py-8">
        <PagesRenderer
          pocId={pocId}
          spec={spec}
          page={activePage}
          selectedRecordId={recordId}
          recordsByEntity={recordsByEntity}
          entitiesByKey={entitiesByKey}
          sandboxState={sandboxState}
          activePersonaKey={activePersonaKey}
          runningFlowKey={runningFlowKey}
          onNavigatePage={navigateToPage}
          onTriggerFlow={executeFlow}
          onCreateRecord={handleCreateRecord}
          onUpdateRecord={handleUpdateRecord}
          onPersonaChange={handlePersonaChange}
        />
      </main>

      {pendingFlowModal ? (
        <FlowInputsModal
          flow={pendingFlowModal.flow}
          inputKeys={pendingFlowModal.inputKeys}
          spec={spec}
          contextRecord={contextRecord}
          onClose={() => setPendingFlowModal(null)}
          onSubmit={async (inputs) => {
            await executeFlow(pendingFlowModal.flow.key, {
              inputs,
              context: pendingFlowModal.context,
            });
          }}
        />
      ) : null}

      <ToastStack
        toasts={toasts}
        onDismiss={(id) =>
          setToasts((prev) => prev.filter((t) => t.id !== id))
        }
      />
    </div>
  );
}
