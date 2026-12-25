import { useState } from "react";
import { ArrowRight, ImageOff, Play } from "lucide-react";
import { resolveAssetUrl } from "../api/client";
import type { BlockSpec } from "../types/spec";

interface BlocksRendererProps {
  pocId: string;
  blocks: BlockSpec[];
  onNavigatePage: (pageKey: string) => void;
  onTriggerFlow: (flowKey: string) => void;
  runningFlowKey?: string | null;
}

function SafeImage({ src, alt }: { src: string | null; alt: string }) {
  const [failed, setFailed] = useState(false);

  if (!src || failed) {
    return (
      <div className="flex items-center justify-center gap-2 rounded-md border border-outline-variant bg-surface-muted h-52 text-sm text-on-surface-muted">
        <ImageOff className="h-4 w-4" aria-hidden="true" />
        <span>{alt || "Image unavailable"}</span>
      </div>
    );
  }

  return (
    <img
      src={src}
      alt={alt}
      onError={() => setFailed(true)}
      className="w-full max-h-80 object-cover rounded-md border border-outline-variant bg-surface-muted"
    />
  );
}

export function BlocksRenderer({
  pocId,
  blocks,
  onNavigatePage,
  onTriggerFlow,
  runningFlowKey,
}: BlocksRendererProps) {
  if (!blocks || blocks.length === 0) return null;

  return (
    <div className="space-y-6">
      {blocks.map((block, idx) => {
        switch (block.type) {
          case "heading":
            return (
              <h2
                key={idx}
                className="font-display text-2xl sm:text-3xl font-extrabold tracking-tight text-deep-navy"
              >
                {block.text}
              </h2>
            );

          case "text":
            return (
              <p
                key={idx}
                className="text-base leading-relaxed text-on-surface-muted max-w-3xl"
              >
                {block.text}
              </p>
            );

          case "image": {
            const resolved = resolveAssetUrl(pocId, block.src);
            return <SafeImage key={idx} src={resolved} alt={block.alt} />;
          }

          case "button": {
            if ("page" in block) {
              return (
                <div key={idx}>
                  <button
                    type="button"
                    onClick={() => onNavigatePage(block.page)}
                    style={{ backgroundColor: "var(--poc-accent)" }}
                    className="inline-flex items-center gap-2 rounded px-4 py-2.5 text-sm font-semibold text-white hover:opacity-90 transition-opacity focus:outline-none focus:ring-2 focus:ring-electric-blue focus:ring-offset-2"
                  >
                    <span>{block.label}</span>
                    <ArrowRight className="h-4 w-4" aria-hidden="true" />
                  </button>
                </div>
              );
            }
            const isRunning = runningFlowKey === block.flow;
            return (
              <div key={idx}>
                <button
                  type="button"
                  disabled={isRunning}
                  onClick={() => onTriggerFlow(block.flow)}
                  style={{ backgroundColor: "var(--poc-accent)" }}
                  className="inline-flex items-center gap-2 rounded px-4 py-2.5 text-sm font-semibold text-white hover:opacity-90 disabled:opacity-50 transition-opacity focus:outline-none focus:ring-2 focus:ring-electric-blue focus:ring-offset-2"
                >
                  <Play className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>{isRunning ? "Running..." : block.label}</span>
                </button>
              </div>
            );
          }

          case "feature_grid":
            return (
              <div
                key={idx}
                className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4"
              >
                {block.items.map((item, i) => (
                  <div
                    key={i}
                    className="rounded-md border border-outline-variant bg-surface-card p-5 shadow-card"
                  >
                    <h3 className="text-base font-bold text-deep-navy">
                      {item.title}
                    </h3>
                    <p className="mt-1.5 text-sm text-on-surface-muted leading-relaxed">
                      {item.text}
                    </p>
                  </div>
                ))}
              </div>
            );

          case "stats":
            return (
              <div
                key={idx}
                className="grid grid-cols-2 sm:grid-cols-4 gap-4"
              >
                {block.items.map((item, i) => (
                  <div
                    key={i}
                    className="rounded-md border border-outline-variant bg-surface-card p-4 shadow-card"
                  >
                    <p className="text-xs font-semibold uppercase tracking-wider text-on-surface-muted">
                      {item.label}
                    </p>
                    <p className="mt-1.5 font-display text-2xl font-extrabold text-deep-navy tabular-nums">
                      {item.value}
                    </p>
                  </div>
                ))}
              </div>
            );

          default:
            return null;
        }
      })}
    </div>
  );
}
