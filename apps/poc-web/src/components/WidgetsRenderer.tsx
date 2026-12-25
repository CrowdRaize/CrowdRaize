import type { EntitySpec, SandboxRecord, WidgetSpec } from "../types/spec";
import { formatFieldValue, formatMoney, formatNumber } from "../utils/format";

interface WidgetsRendererProps {
  widgets: WidgetSpec[];
  currency: string;
  recordsByEntity: Record<string, SandboxRecord[]>;
  entitiesByKey: Record<string, EntitySpec>;
  onSelectRecord?: (entityKey: string, recordId: string) => void;
}

const CHART_PALETTE = [
  "#174A80",
  "#19A89A",
  "#2878D0",
  "#0B2850",
  "#8DB5EA",
  "#006A61",
];

function computeStatValue(
  widget: Extract<WidgetSpec, { type: "stat" }>,
  records: SandboxRecord[],
  entity: EntitySpec | undefined,
  currency: string,
): string {
  if (widget.aggregate === "count") {
    return formatNumber(records.length);
  }
  const fieldKey = widget.field;
  if (!fieldKey) return "0";
  const nums = records
    .map((r) => Number(r[fieldKey]))
    .filter((n) => Number.isFinite(n));
  if (nums.length === 0) return "0";
  const total = nums.reduce((acc, n) => acc + n, 0);
  const result = widget.aggregate === "avg" ? total / nums.length : total;
  const fieldDef = entity?.fields.find((f) => f.key === fieldKey);
  if (fieldDef?.type === "money") {
    return formatMoney(result, currency);
  }
  return formatNumber(result);
}

function groupRecords(
  records: SandboxRecord[],
  groupBy: string,
  valueKey: string,
): Array<{ label: string; value: number }> {
  const buckets = new Map<string, number>();
  for (const rec of records) {
    const rawGroup = rec[groupBy];
    const label =
      rawGroup === null || rawGroup === undefined || rawGroup === ""
        ? "Other"
        : String(rawGroup);
    const inc =
      valueKey === "count"
        ? 1
        : Number.isFinite(Number(rec[valueKey]))
          ? Number(rec[valueKey])
          : 0;
    buckets.set(label, (buckets.get(label) ?? 0) + inc);
  }
  return Array.from(buckets.entries()).map(([label, value]) => ({
    label,
    value,
  }));
}

export function WidgetsRenderer({
  widgets,
  currency,
  recordsByEntity,
  entitiesByKey,
  onSelectRecord,
}: WidgetsRendererProps) {
  if (!widgets || widgets.length === 0) return null;

  const statWidgets = widgets.filter((w) => w.type === "stat");
  const otherWidgets = widgets.filter((w) => w.type !== "stat");

  return (
    <div className="space-y-6">
      {statWidgets.length > 0 ? (
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
          {statWidgets.map((w, idx) => {
            const recs = recordsByEntity[w.entity] ?? [];
            const ent = entitiesByKey[w.entity];
            return (
              <div
                key={idx}
                className="rounded-md border border-outline-variant bg-surface-card p-5 shadow-card"
              >
                <p className="text-xs font-semibold uppercase tracking-wider text-on-surface-muted">
                  {w.title}
                </p>
                <p className="mt-2 font-display text-3xl font-extrabold text-deep-navy tabular-nums">
                  {computeStatValue(w, recs, ent, currency)}
                </p>
              </div>
            );
          })}
        </div>
      ) : null}

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        {otherWidgets.map((w, idx) => {
          const recs = recordsByEntity[w.entity] ?? [];
          const ent = entitiesByKey[w.entity];

          if (w.type === "bar_chart") {
            const series = groupRecords(recs, w.group_by, w.value);
            const maxVal = Math.max(1, ...series.map((s) => s.value));
            return (
              <div
                key={idx}
                className="rounded-md border border-outline-variant bg-surface-card p-5 shadow-card"
              >
                <h3 className="text-base font-bold text-deep-navy mb-4">
                  {w.title}
                </h3>
                {series.length === 0 ? (
                  <p className="text-sm text-on-surface-muted">No data yet.</p>
                ) : (
                  <div className="space-y-3">
                    {series.map((item, i) => (
                      <div key={item.label} className="space-y-1">
                        <div className="flex items-center justify-between text-xs font-semibold">
                          <span className="text-dark-text">{item.label}</span>
                          <span className="text-on-surface-muted tabular-nums">
                            {formatNumber(item.value)}
                          </span>
                        </div>
                        <div className="h-2.5 w-full rounded-full bg-surface-muted overflow-hidden">
                          <div
                            className="h-full rounded-full"
                            style={{
                              width: `${Math.max(4, (item.value / maxVal) * 100)}%`,
                              backgroundColor: CHART_PALETTE[i % CHART_PALETTE.length],
                            }}
                          />
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            );
          }

          if (w.type === "line_chart") {
            const series = groupRecords(recs, w.group_by, w.value);
            const maxVal = Math.max(1, ...series.map((s) => s.value));
            const width = 320;
            const height = 120;
            const pad = 16;
            const points = series
              .map((s, i) => {
                const x =
                  series.length === 1
                    ? width / 2
                    : pad + (i / (series.length - 1)) * (width - pad * 2);
                const y = height - pad - (s.value / maxVal) * (height - pad * 2);
                return `${x.toFixed(1)},${y.toFixed(1)}`;
              })
              .join(" ");

            return (
              <div
                key={idx}
                className="rounded-md border border-outline-variant bg-surface-card p-5 shadow-card"
              >
                <h3 className="text-base font-bold text-deep-navy mb-4">
                  {w.title}
                </h3>
                {series.length === 0 ? (
                  <p className="text-sm text-on-surface-muted">No data yet.</p>
                ) : (
                  <div className="space-y-3">
                    <svg
                      viewBox={`0 0 ${width} ${height}`}
                      className="w-full h-32 overflow-visible"
                      role="img"
                      aria-label={w.title}
                    >
                      <line
                        x1={pad}
                        y1={height - pad}
                        x2={width - pad}
                        y2={height - pad}
                        stroke="#DFE2ED"
                        strokeWidth="1"
                      />
                      {series.length > 1 ? (
                        <polyline
                          fill="none"
                          stroke="#174A80"
                          strokeWidth="2.5"
                          strokeLinecap="round"
                          strokeLinejoin="round"
                          points={points}
                        />
                      ) : null}
                      {series.map((s, i) => {
                        const x =
                          series.length === 1
                            ? width / 2
                            : pad + (i / (series.length - 1)) * (width - pad * 2);
                        const y =
                          height - pad - (s.value / maxVal) * (height - pad * 2);
                        return (
                          <circle
                            key={s.label}
                            cx={x}
                            cy={y}
                            r="4"
                            fill="#19A89A"
                            stroke="#FFFFFF"
                            strokeWidth="1.5"
                          />
                        );
                      })}
                    </svg>
                    <div className="flex flex-wrap gap-3 text-xs">
                      {series.map((s) => (
                        <div
                          key={s.label}
                          className="rounded bg-surface-muted px-2.5 py-1 text-dark-text tabular-nums"
                        >
                          <span className="font-semibold">{s.label}:</span>{" "}
                          {formatNumber(s.value)}
                        </div>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            );
          }

          if (w.type === "pie_chart") {
            const series = groupRecords(recs, w.group_by, w.value);
            const total = series.reduce((acc, s) => acc + s.value, 0) || 1;
            let cumulative = 0;
            const radius = 40;
            const circumference = 2 * Math.PI * radius;

            return (
              <div
                key={idx}
                className="rounded-md border border-outline-variant bg-surface-card p-5 shadow-card"
              >
                <h3 className="text-base font-bold text-deep-navy mb-4">
                  {w.title}
                </h3>
                {series.length === 0 ? (
                  <p className="text-sm text-on-surface-muted">No data yet.</p>
                ) : (
                  <div className="flex flex-col sm:flex-row items-center gap-6">
                    <svg
                      viewBox="0 0 110 110"
                      className="w-28 h-28 shrink-0 -rotate-90"
                      role="img"
                      aria-label={w.title}
                    >
                      {series.map((s, i) => {
                        const frac = s.value / total;
                        const dash = frac * circumference;
                        const offset = -cumulative * circumference;
                        cumulative += frac;
                        return (
                          <circle
                            key={s.label}
                            cx="55"
                            cy="55"
                            r={radius}
                            fill="transparent"
                            stroke={CHART_PALETTE[i % CHART_PALETTE.length]}
                            strokeWidth="18"
                            strokeDasharray={`${dash} ${circumference}`}
                            strokeDashoffset={offset}
                          />
                        );
                      })}
                    </svg>
                    <ul className="space-y-1.5 text-xs flex-1 w-full">
                      {series.map((s, i) => (
                        <li
                          key={s.label}
                          className="flex items-center justify-between gap-2"
                        >
                          <span className="inline-flex items-center gap-2 font-semibold text-dark-text">
                            <span
                              className="h-2.5 w-2.5 rounded-full shrink-0"
                              style={{
                                backgroundColor:
                                  CHART_PALETTE[i % CHART_PALETTE.length],
                              }}
                              aria-hidden="true"
                            />
                            {s.label}
                          </span>
                          <span className="text-on-surface-muted tabular-nums">
                            {formatNumber(s.value)} (
                            {Math.round((s.value / total) * 100)}%)
                          </span>
                        </li>
                      ))}
                    </ul>
                  </div>
                )}
              </div>
            );
          }

          if (w.type === "table") {
            return (
              <div
                key={idx}
                className="lg:col-span-2 rounded-md border border-outline-variant bg-surface-card shadow-card overflow-hidden"
              >
                <div className="px-5 py-3.5 border-b border-outline-variant">
                  <h3 className="text-base font-bold text-deep-navy">
                    {w.title}
                  </h3>
                </div>
                <div className="overflow-x-auto">
                  <table className="min-w-full divide-y divide-outline-variant text-sm">
                    <thead className="bg-surface-muted">
                      <tr>
                        {w.columns.map((colKey) => {
                          const f = ent?.fields.find((fld) => fld.key === colKey);
                          return (
                            <th
                              key={colKey}
                              className="px-4 py-2.5 text-left text-xs font-semibold uppercase tracking-wider text-on-surface-muted"
                            >
                              {f?.label ?? colKey}
                            </th>
                          );
                        })}
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-outline-variant bg-white">
                      {recs.length === 0 ? (
                        <tr>
                          <td
                            colSpan={w.columns.length}
                            className="px-4 py-6 text-center text-on-surface-muted"
                          >
                            No records found.
                          </td>
                        </tr>
                      ) : (
                        recs.map((rec) => (
                          <tr
                            key={rec.id}
                            onClick={
                              onSelectRecord
                                ? () => onSelectRecord(w.entity, rec.id)
                                : undefined
                            }
                            className={
                              onSelectRecord
                                ? "hover:bg-surface-muted/60 cursor-pointer"
                                : undefined
                            }
                          >
                            {w.columns.map((colKey) => {
                              const f = ent?.fields.find(
                                (fld) => fld.key === colKey,
                              );
                              const formatted = f
                                ? formatFieldValue(
                                    rec[colKey],
                                    f,
                                    currency,
                                    recordsByEntity,
                                    entitiesByKey,
                                  )
                                : String(rec[colKey] ?? "—");
                              return (
                                <td
                                  key={colKey}
                                  className="px-4 py-3 text-dark-text tabular-nums whitespace-nowrap"
                                >
                                  {formatted}
                                </td>
                              );
                            })}
                          </tr>
                        ))
                      )}
                    </tbody>
                  </table>
                </div>
              </div>
            );
          }

          return null;
        })}
      </div>
    </div>
  );
}
