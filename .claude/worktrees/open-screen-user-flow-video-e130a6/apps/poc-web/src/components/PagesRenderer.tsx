import { useMemo, useState } from "react";
import {
  CheckCircle2,
  CreditCard,
  Edit3,
  Eye,
  Plus,
  Search,
  ShoppingBag,
  User,
  X,
  XCircle,
} from "lucide-react";
import { resolveAssetUrl } from "../api/client";
import type {
  EntityField,
  EntitySpec,
  PageSpec,
  PocSpec,
  SandboxRecord,
  SandboxState,
} from "../types/spec";
import {
  formatFieldValue,
  formatMoney,
  getRecordDisplayLabel,
} from "../utils/format";
import { BlocksRenderer } from "./BlocksRenderer";
import { EntityForm } from "./EntityForm";
import { WidgetsRenderer } from "./WidgetsRenderer";

interface PagesRendererProps {
  pocId: string;
  spec: PocSpec;
  page: PageSpec;
  selectedRecordId?: string | null;
  recordsByEntity: Record<string, SandboxRecord[]>;
  entitiesByKey: Record<string, EntitySpec>;
  sandboxState: SandboxState | null;
  activePersonaKey: string | null;
  runningFlowKey: string | null;
  onNavigatePage: (pageKey: string, recordId?: string) => void;
  onTriggerFlow: (
    flowKey: string,
    opts?: { inputs?: Record<string, unknown>; context?: Record<string, unknown> },
  ) => Promise<void>;
  onCreateRecord: (
    entityKey: string,
    values: Record<string, unknown>,
  ) => Promise<void>;
  onUpdateRecord: (
    entityKey: string,
    recordId: string,
    values: Record<string, unknown>,
  ) => Promise<void>;
  onPersonaChange: (personaKey: string) => void;
}

export function PagesRenderer({
  pocId,
  spec,
  page,
  selectedRecordId,
  recordsByEntity,
  entitiesByKey,
  sandboxState,
  activePersonaKey,
  runningFlowKey,
  onNavigatePage,
  onTriggerFlow,
  onCreateRecord,
  onUpdateRecord,
  onPersonaChange,
}: PagesRendererProps) {
  const [searchQuery, setSearchQuery] = useState("");
  const [drawerMode, setDrawerMode] = useState<
    | { kind: "create"; entity: EntitySpec }
    | { kind: "edit"; entity: EntitySpec; record: SandboxRecord }
    | null
  >(null);

  const entity = page.entity ? entitiesByKey[page.entity] : undefined;
  const records = page.entity ? (recordsByEntity[page.entity] ?? []) : [];

  const detailPageForEntity = useMemo(
    () =>
      spec.pages.find(
        (p) => p.type === "detail" && p.entity === page.entity,
      ),
    [spec.pages, page.entity],
  );

  const filteredRecords = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    if (!q) return records;
    return records.filter((rec) =>
      Object.values(rec).some(
        (v) => v !== null && v !== undefined && String(v).toLowerCase().includes(q),
      ),
    );
  }, [records, searchQuery]);

  const renderFieldCell = (rec: SandboxRecord, field: EntityField) => {
    const raw = rec[field.key];
    if (field.type === "boolean") {
      return raw ? (
        <span className="inline-flex items-center gap-1 rounded-full bg-success-container text-on-success-container px-2 py-0.5 text-xs font-semibold">
          <CheckCircle2 className="h-3 w-3" aria-hidden="true" />
          Yes
        </span>
      ) : (
        <span className="inline-flex items-center gap-1 rounded-full bg-surface-muted text-on-surface-muted px-2 py-0.5 text-xs font-semibold">
          <XCircle className="h-3 w-3" aria-hidden="true" />
          No
        </span>
      );
    }
    if (field.type === "image") {
      const url = resolveAssetUrl(pocId, typeof raw === "string" ? raw : null);
      if (!url) return <span className="text-on-surface-muted">—</span>;
      return (
        <img
          src={url}
          alt={field.label}
          className="h-9 w-12 rounded object-cover border border-outline-variant bg-surface-muted"
        />
      );
    }
    if (field.type === "enum" && raw) {
      return (
        <span className="inline-flex items-center rounded-full bg-primary-container text-on-primary-container px-2.5 py-0.5 text-xs font-semibold">
          {String(raw)}
        </span>
      );
    }
    return (
      <span className="tabular-nums">
        {formatFieldValue(raw, field, spec.currency, recordsByEntity, entitiesByKey)}
      </span>
    );
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4 border-b border-outline-variant pb-4">
        <div>
          <h1 className="font-display text-2xl sm:text-3xl font-extrabold text-deep-navy">
            {page.title}
          </h1>
        </div>
        {(page.type === "list" || page.type === "order") && entity ? (
          <button
            type="button"
            onClick={() => setDrawerMode({ kind: "create", entity })}
            style={{ backgroundColor: "var(--poc-accent)" }}
            className="inline-flex items-center gap-1.5 rounded px-4 py-2 text-sm font-semibold text-white hover:opacity-90 focus:outline-none focus:ring-2 focus:ring-electric-blue focus:ring-offset-2"
          >
            <Plus className="h-4 w-4" aria-hidden="true" />
            New {entity.label}
          </button>
        ) : null}
      </div>

      {/* Landing / Content / Hidden fallback if no blocks */}
      {(page.type === "landing" || page.type === "content" || page.type === "hidden") &&
      (!page.blocks || page.blocks.length === 0) ? (
        <div className="rounded-md border border-outline-variant bg-surface-card p-6 sm:p-8 shadow-card space-y-4">
          <h2 className="font-display text-2xl font-extrabold text-deep-navy">
            {spec.branding.product_name}
          </h2>
          {spec.branding.tagline ? (
            <p className="text-base text-on-surface-muted max-w-2xl">
              {spec.branding.tagline}
            </p>
          ) : null}
          {spec.pages.find((p) => p.key !== page.key && p.nav.show) ? (
            <button
              type="button"
              onClick={() => {
                const next = spec.pages.find(
                  (p) => p.key !== page.key && p.nav.show,
                );
                if (next) onNavigatePage(next.key);
              }}
              style={{ backgroundColor: "var(--poc-accent)" }}
              className="rounded px-4 py-2 text-sm font-semibold text-white hover:opacity-90"
            >
              Explore {spec.pages.find((p) => p.key !== page.key && p.nav.show)?.title}
            </button>
          ) : null}
        </div>
      ) : null}

      {/* List & Order pages */}
      {(page.type === "list" || page.type === "order") && entity ? (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="relative flex-1 min-w-[220px] max-w-sm">
              <Search
                className="h-4 w-4 text-on-surface-muted absolute left-3 top-1/2 -translate-y-1/2"
                aria-hidden="true"
              />
              <input
                type="search"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder={`Search ${entity.label.toLowerCase()}s...`}
                aria-label={`Search ${entity.label}`}
                className="w-full rounded border border-outline-variant bg-white pl-9 pr-3 py-2 text-sm text-dark-text focus:border-electric-blue focus:outline-none focus:ring-2 focus:ring-electric-blue/20"
              />
            </div>
            <span className="text-xs font-semibold text-on-surface-muted tabular-nums">
              {filteredRecords.length} {filteredRecords.length === 1 ? "record" : "records"}
            </span>
          </div>

          <div className="rounded-md border border-outline-variant bg-surface-card shadow-card overflow-hidden">
            <div className="overflow-x-auto">
              <table className="min-w-full divide-y divide-outline-variant text-sm">
                <thead className="bg-surface-muted">
                  <tr>
                    {entity.fields
                      .filter((f) => !f.hidden)
                      .slice(0, 6)
                      .map((f) => (
                        <th
                          key={f.key}
                          className="px-4 py-3 text-left text-xs font-semibold uppercase tracking-wider text-on-surface-muted"
                        >
                          {f.label}
                        </th>
                      ))}
                    <th className="px-4 py-3 text-right text-xs font-semibold uppercase tracking-wider text-on-surface-muted">
                      Actions
                    </th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-outline-variant bg-white">
                  {filteredRecords.length === 0 ? (
                    <tr>
                      <td
                        colSpan={entity.fields.filter((f) => !f.hidden).slice(0, 6).length + 1}
                        className="px-4 py-8 text-center text-on-surface-muted"
                      >
                        No {entity.label.toLowerCase()} records match your filter.
                      </td>
                    </tr>
                  ) : (
                    filteredRecords.map((rec) => (
                      <tr key={rec.id} className="hover:bg-surface-muted/40">
                        {entity.fields
                          .filter((f) => !f.hidden)
                          .slice(0, 6)
                          .map((f) => (
                            <td
                              key={f.key}
                              className="px-4 py-3 text-dark-text max-w-xs truncate"
                            >
                              {renderFieldCell(rec, f)}
                            </td>
                          ))}
                        <td className="px-4 py-3 text-right whitespace-nowrap">
                          <div className="inline-flex items-center gap-2">
                            {detailPageForEntity ? (
                              <button
                                type="button"
                                onClick={() =>
                                  onNavigatePage(detailPageForEntity.key, rec.id)
                                }
                                className="inline-flex items-center gap-1 rounded border border-outline-variant bg-white px-2.5 py-1 text-xs font-semibold text-royal-blue hover:bg-surface-muted"
                              >
                                <Eye className="h-3.5 w-3.5" aria-hidden="true" />
                                View
                              </button>
                            ) : null}
                            <button
                              type="button"
                              onClick={() =>
                                setDrawerMode({ kind: "edit", entity, record: rec })
                              }
                              className="inline-flex items-center gap-1 rounded border border-outline-variant bg-white px-2.5 py-1 text-xs font-semibold text-dark-text hover:bg-surface-muted"
                            >
                              <Edit3 className="h-3.5 w-3.5" aria-hidden="true" />
                              Edit
                            </button>
                          </div>
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      ) : null}

      {/* Detail page */}
      {page.type === "detail" && entity ? (
        (() => {
          const activeRecord =
            (selectedRecordId
              ? records.find((r) => r.id === selectedRecordId)
              : undefined) ?? records[0];
          if (!activeRecord) {
            return (
              <div className="rounded-md border border-outline-variant bg-surface-card p-6 text-sm text-on-surface-muted">
                No {entity.label.toLowerCase()} records available to inspect.
              </div>
            );
          }

          return (
            <div className="rounded-md border border-outline-variant bg-surface-card p-6 shadow-card space-y-6">
              <div className="flex flex-wrap items-center justify-between gap-4 border-b border-outline-variant pb-4">
                <div>
                  <span className="text-xs font-mono text-on-surface-muted">
                    {entity.label} · {activeRecord.id}
                  </span>
                  <h2 className="font-display text-xl font-bold text-deep-navy mt-0.5">
                    {getRecordDisplayLabel(activeRecord, entity)}
                  </h2>
                </div>
                <div className="flex flex-wrap items-center gap-2.5">
                  {records.length > 1 ? (
                    <select
                      aria-label={`Select ${entity.label}`}
                      value={activeRecord.id}
                      onChange={(e) => onNavigatePage(page.key, e.target.value)}
                      className="rounded border border-outline-variant bg-white px-3 py-1.5 text-xs font-semibold text-dark-text"
                    >
                      {records.map((r) => (
                        <option key={r.id} value={r.id}>
                          {getRecordDisplayLabel(r, entity)} ({r.id})
                        </option>
                      ))}
                    </select>
                  ) : null}
                  <button
                    type="button"
                    onClick={() =>
                      setDrawerMode({ kind: "edit", entity, record: activeRecord })
                    }
                    className="inline-flex items-center gap-1.5 rounded border border-outline-variant bg-white px-3 py-1.5 text-xs font-semibold text-dark-text hover:bg-surface-muted"
                  >
                    <Edit3 className="h-3.5 w-3.5" aria-hidden="true" />
                    Edit
                  </button>
                </div>
              </div>

              <dl className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                {entity.fields
                  .filter((f) => !f.hidden)
                  .map((f) => (
                    <div
                      key={f.key}
                      className="rounded border border-outline-variant/70 bg-surface-muted/40 p-3.5"
                    >
                      <dt className="text-xs font-semibold uppercase tracking-wider text-on-surface-muted">
                        {f.label}
                      </dt>
                      <dd className="mt-1.5 text-sm font-medium text-dark-text">
                        {f.type === "image" ? (
                          (() => {
                            const url = resolveAssetUrl(
                              pocId,
                              typeof activeRecord[f.key] === "string"
                                ? String(activeRecord[f.key])
                                : null,
                            );
                            return url ? (
                              <img
                                src={url}
                                alt={f.label}
                                className="h-36 w-full max-w-xs rounded object-cover border border-outline-variant"
                              />
                            ) : (
                              "—"
                            );
                          })()
                        ) : (
                          renderFieldCell(activeRecord, f)
                        )}
                      </dd>
                    </div>
                  ))}
              </dl>
            </div>
          );
        })()
      ) : null}

      {/* Form page */}
      {page.type === "form" && entity ? (
        <div className="max-w-xl rounded-md border border-outline-variant bg-surface-card p-6 shadow-card">
          <EntityForm
            entity={entity}
            fieldsToRender={
              page.form?.fields
                ? page.form.fields
                    .map((fk) => entity.fields.find((f) => f.key === fk))
                    .filter((f): f is EntityField => Boolean(f))
                : undefined
            }
            recordsByEntity={recordsByEntity}
            entitiesByKey={entitiesByKey}
            submitLabel={page.form?.submit_flow ? "Submit" : `Create ${entity.label}`}
            onSubmit={async (values) => {
              if (page.form?.submit_flow) {
                await onTriggerFlow(page.form.submit_flow, {
                  inputs: values,
                  context: selectedRecordId ? { record_id: selectedRecordId } : {},
                });
              } else {
                await onCreateRecord(entity.key, values);
              }
            }}
          />
        </div>
      ) : null}

      {/* Dashboard page */}
      {page.type === "dashboard" && page.widgets ? (
        <WidgetsRenderer
          widgets={page.widgets}
          currency={spec.currency}
          recordsByEntity={recordsByEntity}
          entitiesByKey={entitiesByKey}
          onSelectRecord={(entKey, recId) => {
            const target = spec.pages.find(
              (p) => p.type === "detail" && p.entity === entKey,
            );
            if (target) onNavigatePage(target.key, recId);
          }}
        />
      ) : null}

      {/* Checkout page */}
      {page.type === "checkout" && page.checkout ? (
        (() => {
          const cartEntityKey = page.checkout.cart_entity;
          const cartEntity = entitiesByKey[cartEntityKey];
          const cartRecords = recordsByEntity[cartEntityKey] ?? [];
          const totalField = page.checkout.total_field;
          const totalAmount = cartRecords.reduce((sum, rec) => {
            const val = Number(rec[totalField]);
            return Number.isFinite(val) ? sum + val : sum;
          }, 0);
          const payFlowKey = page.checkout.pay_flow;

          return (
            <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
              <div className="lg:col-span-2 rounded-md border border-outline-variant bg-surface-card p-5 shadow-card space-y-4">
                <div className="flex items-center gap-2">
                  <ShoppingBag className="h-4 w-4 text-royal-blue" aria-hidden="true" />
                  <h2 className="text-lg font-bold text-deep-navy">
                    {cartEntity?.label ?? cartEntityKey} Items
                  </h2>
                </div>
                {cartRecords.length === 0 ? (
                  <p className="text-sm text-on-surface-muted">
                    No items in checkout yet.
                  </p>
                ) : (
                  <ul className="divide-y divide-outline-variant">
                    {cartRecords.map((rec) => (
                      <li
                        key={rec.id}
                        className="py-3 flex items-center justify-between gap-4 text-sm"
                      >
                        <div>
                          <p className="font-semibold text-dark-text">
                            {getRecordDisplayLabel(rec, cartEntity)}
                          </p>
                          <p className="text-xs font-mono text-on-surface-muted">
                            {rec.id}
                          </p>
                        </div>
                        <span className="font-semibold text-deep-navy tabular-nums">
                          {formatMoney(rec[totalField], spec.currency)}
                        </span>
                      </li>
                    ))}
                  </ul>
                )}
              </div>

              <div className="rounded-md border border-outline-variant bg-surface-card p-5 shadow-card space-y-4 h-fit">
                <h2 className="text-lg font-bold text-deep-navy">Order Summary</h2>
                <div className="flex items-center justify-between border-t border-outline-variant pt-3 text-base font-bold text-deep-navy">
                  <span>Total</span>
                  <span className="tabular-nums">
                    {formatMoney(totalAmount, spec.currency)}
                  </span>
                </div>
                <button
                  type="button"
                  disabled={runningFlowKey === payFlowKey}
                  onClick={() =>
                    onTriggerFlow(payFlowKey, {
                      inputs: { amount: totalAmount },
                    })
                  }
                  style={{ backgroundColor: "var(--poc-accent)" }}
                  className="w-full inline-flex items-center justify-center gap-2 rounded px-4 py-2.5 text-sm font-semibold text-white hover:opacity-90 disabled:opacity-50"
                >
                  <CreditCard className="h-4 w-4" aria-hidden="true" />
                  {runningFlowKey === payFlowKey ? "Processing..." : "Simulate Payment"}
                </button>
              </div>
            </div>
          );
        })()
      ) : null}

      {/* Profile page */}
      {page.type === "profile" ? (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
          <div className="rounded-md border border-outline-variant bg-surface-card p-6 shadow-card space-y-4">
            <div className="flex items-center gap-2">
              <User className="h-4 w-4 text-royal-blue" aria-hidden="true" />
              <h2 className="text-lg font-bold text-deep-navy">Active Persona</h2>
            </div>
            <div className="space-y-2.5">
              {spec.personas.map((persona) => {
                const isActive = persona.key === activePersonaKey;
                return (
                  <button
                    key={persona.key}
                    type="button"
                    onClick={() => onPersonaChange(persona.key)}
                    className={`w-full flex items-center justify-between rounded border p-3 text-left transition-colors ${
                      isActive
                        ? "border-royal-blue bg-primary-container/60"
                        : "border-outline-variant bg-white hover:bg-surface-muted"
                    }`}
                  >
                    <div className="flex items-center gap-3">
                      <span
                        className="h-8 w-8 rounded-full flex items-center justify-center text-xs font-bold text-white shrink-0"
                        style={{ backgroundColor: persona.avatar_color }}
                      >
                        {persona.name.slice(0, 2).toUpperCase()}
                      </span>
                      <div>
                        <p className="text-sm font-bold text-deep-navy">
                          {persona.name}
                        </p>
                        <p className="text-xs text-on-surface-muted">
                          {persona.role_label}
                        </p>
                      </div>
                    </div>
                    {isActive ? (
                      <span className="text-xs font-semibold text-royal-blue">
                        Active
                      </span>
                    ) : null}
                  </button>
                );
              })}
            </div>
          </div>

          {sandboxState ? (
            <div className="rounded-md border border-outline-variant bg-surface-card p-6 shadow-card space-y-3 h-fit">
              <h2 className="text-lg font-bold text-deep-navy">Sandbox Session</h2>
              <p className="text-sm text-on-surface-muted">
                Changes made in this demo are isolated to your browser session.
              </p>
              <p className="font-mono text-sm text-deep-navy tabular-nums">
                Changed records: {sandboxState.changed_records} /{" "}
                {sandboxState.max_changed_records}
              </p>
            </div>
          ) : null}
        </div>
      ) : null}

      {/* Page blocks */}
      {page.blocks && page.blocks.length > 0 ? (
        <BlocksRenderer
          pocId={pocId}
          blocks={page.blocks}
          onNavigatePage={(pKey) => onNavigatePage(pKey)}
          onTriggerFlow={(fKey) =>
            onTriggerFlow(fKey, {
              context: selectedRecordId
                ? { record_id: selectedRecordId }
                : page.type === "detail" && records[0]
                  ? { record_id: records[0].id }
                  : {},
            })
          }
          runningFlowKey={runningFlowKey}
        />
      ) : null}

      {/* Create / Edit slide-over drawer */}
      {drawerMode ? (
        <div
          className="fixed inset-0 z-50 flex justify-end bg-deep-navy/40"
          role="dialog"
          aria-modal="true"
          aria-labelledby="drawer-title"
        >
          <div className="w-full max-w-md bg-white h-full overflow-y-auto p-6 shadow-drawer flex flex-col">
            <div className="flex items-center justify-between border-b border-outline-variant pb-4 mb-5">
              <h2 id="drawer-title" className="text-lg font-bold text-deep-navy">
                {drawerMode.kind === "create"
                  ? `New ${drawerMode.entity.label}`
                  : `Edit ${drawerMode.entity.label}`}
              </h2>
              <button
                type="button"
                onClick={() => setDrawerMode(null)}
                aria-label="Close drawer"
                className="rounded p-1 text-on-surface-muted hover:bg-surface-muted focus:outline-none focus:ring-2 focus:ring-electric-blue"
              >
                <X className="h-5 w-5" aria-hidden="true" />
              </button>
            </div>
            <EntityForm
              entity={drawerMode.entity}
              initialValues={
                drawerMode.kind === "edit" ? drawerMode.record : undefined
              }
              recordsByEntity={recordsByEntity}
              entitiesByKey={entitiesByKey}
              submitLabel={
                drawerMode.kind === "create" ? "Create" : "Save changes"
              }
              onCancel={() => setDrawerMode(null)}
              onSubmit={async (values) => {
                if (drawerMode.kind === "create") {
                  await onCreateRecord(drawerMode.entity.key, values);
                } else {
                  await onUpdateRecord(
                    drawerMode.entity.key,
                    drawerMode.record.id,
                    values,
                  );
                }
                setDrawerMode(null);
              }}
            />
          </div>
        </div>
      ) : null}
    </div>
  );
}
