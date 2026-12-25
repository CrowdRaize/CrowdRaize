import { useId, useState } from "react";
import { compactDollars, dollarsExact, niceCeil } from "../format";

type Point = { date: string; total: number };
const W = 720;
const H = 240;
const M = { top: 12, right: 16, bottom: 28, left: 56 };

const day = (iso: string) => new Date(`${iso}T00:00:00Z`).getTime();
const label = (iso: string) => new Date(`${iso}T00:00:00Z`).toLocaleDateString("en-US", { month: "short", day: "numeric", timeZone: "UTC" });

/**
 * Cumulative capital received, one series. A single series needs no legend box (the heading names it); the 2px line
 * and light area sit on a recessive grid. Hover or arrow keys move a crosshair and show the exact figure; the same
 * numbers are available as a table for screen readers.
 */
export function TrendChart({ points }: { points: Point[] }) {
  const tableId = useId();
  const [active, setActive] = useState<number | null>(null);
  const [showTable, setShowTable] = useState(false);

  if (points.length < 2) {
    return <p className="rounded bg-surface-muted p-gutter-md text-body-sm text-on-surface-muted">The trend appears here once your first payments arrive.</p>;
  }

  const top = niceCeil(points[points.length - 1]!.total);
  const t0 = day(points[0]!.date);
  const t1 = day(points[points.length - 1]!.date);
  const x = (d: string) => M.left + ((day(d) - t0) / Math.max(1, t1 - t0)) * (W - M.left - M.right);
  const y = (v: number) => M.top + (1 - v / top) * (H - M.top - M.bottom);
  const line = points.map((p, i) => `${i ? "L" : "M"}${x(p.date).toFixed(1)},${y(p.total).toFixed(1)}`).join(" ");
  const area = `${line} L${x(points[points.length - 1]!.date).toFixed(1)},${y(0)} L${x(points[0]!.date).toFixed(1)},${y(0)} Z`;
  const ticks = [0, 0.25, 0.5, 0.75, 1].map((f) => f * top);
  const xTicks =
    points.length === 2
      ? [points[0]!, points[1]!]
      : [points[0]!, points[Math.floor((points.length - 1) / 2)]!, points[points.length - 1]!];
  const a = active === null ? null : points[active]!;

  const nearest = (clientX: number, rect: DOMRect) => {
    const px = ((clientX - rect.left) / rect.width) * W;
    let best = 0;
    points.forEach((p, i) => {
      if (Math.abs(x(p.date) - px) < Math.abs(x(points[best]!.date) - px)) best = i;
    });
    return best;
  };

  return (
    <div className="flex flex-col gap-gutter-xs">
      <div className="relative">
        <svg
          viewBox={`0 0 ${W} ${H}`}
          role="img"
          tabIndex={0}
          aria-label={`Cumulative capital raised, from ${label(points[0]!.date)} to ${label(points[points.length - 1]!.date)}, reaching ${dollarsExact(points[points.length - 1]!.total)}. Use the arrow keys to read each day.`}
          className="h-auto w-full touch-pan-y"
          onMouseMove={(e) => setActive(nearest(e.clientX, e.currentTarget.getBoundingClientRect()))}
          onMouseLeave={() => setActive(null)}
          onBlur={() => setActive(null)}
          onKeyDown={(e) => {
            if (e.key === "ArrowRight") setActive((i) => Math.min(points.length - 1, (i ?? -1) + 1));
            else if (e.key === "ArrowLeft") setActive((i) => Math.max(0, (i ?? points.length) - 1));
            else if (e.key === "Escape") setActive(null);
            else return;
            e.preventDefault();
          }}
        >
          {ticks.map((v) => (
            <g key={v}>
              <line x1={M.left} x2={W - M.right} y1={y(v)} y2={y(v)} className="stroke-outline-variant" strokeWidth={1} />
              <text x={M.left - 8} y={y(v) + 4} textAnchor="end" className="fill-on-surface-muted text-[11px]">{compactDollars(v)}</text>
            </g>
          ))}
          {xTicks.map((p, i) => (
            <text key={p.date} x={x(p.date)} y={H - 8} textAnchor={i === 0 ? "start" : i === xTicks.length - 1 ? "end" : "middle"} className="fill-on-surface-muted text-[11px]">{label(p.date)}</text>
          ))}
          <path d={area} className="fill-primary/10" />
          <path d={line} fill="none" className="stroke-primary" strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" />
          {a && (
            <g>
              <line x1={x(a.date)} x2={x(a.date)} y1={M.top} y2={H - M.bottom} className="stroke-on-surface-muted" strokeDasharray="3 3" />
              <circle cx={x(a.date)} cy={y(a.total)} r={4} className="fill-primary stroke-surface-card" strokeWidth={2} />
            </g>
          )}
        </svg>
        {a && (
          <div
            role="status"
            className="pointer-events-none absolute top-0 -translate-x-1/2 rounded border border-outline-variant bg-surface-card px-2 py-1 text-body-sm shadow-card"
            style={{ left: `${Math.min(88, Math.max(12, (x(a.date) / W) * 100))}%` }}
          >
            <p className="text-label-sm text-on-surface-muted">{label(a.date)}</p>
            <p className="font-label tabular-nums">{dollarsExact(a.total)}</p>
          </div>
        )}
      </div>
      <button type="button" className="w-fit font-label text-label-md text-primary hover:underline" aria-expanded={showTable} aria-controls={tableId} onClick={() => setShowTable((v) => !v)}>
        {showTable ? "Hide" : "View"} as a table
      </button>
      {showTable && (
        <div id={tableId} className="max-h-48 overflow-auto">
          <table className="w-full text-left text-body-sm tabular-nums">
            <thead className="text-on-surface-muted"><tr><th scope="col" className="py-1">Date</th><th scope="col" className="py-1 text-right">Cumulative raised</th></tr></thead>
            <tbody>{points.map((p) => <tr key={p.date} className="border-t border-outline-variant"><td className="py-1">{label(p.date)}</td><td className="py-1 text-right">{dollarsExact(p.total)}</td></tr>)}</tbody>
          </table>
        </div>
      )}
    </div>
  );
}
