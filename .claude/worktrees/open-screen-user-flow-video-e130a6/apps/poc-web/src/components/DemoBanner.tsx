import { Eye, RotateCcw, Sparkles, UserCheck, ShieldAlert } from "lucide-react";
import type { PersonaSpec, SandboxState } from "../types/spec";

interface DemoBannerProps {
  aiGenerated?: boolean;
  preview?: boolean;
  personas?: PersonaSpec[];
  sandboxState?: SandboxState | null;
  activePersonaKey?: string | null;
  onPersonaChange?: (personaKey: string) => void;
  onReset?: () => void;
  resetting?: boolean;
}

export function DemoBanner({
  aiGenerated = false,
  preview = false,
  personas = [],
  sandboxState,
  activePersonaKey,
  onPersonaChange,
  onReset,
  resetting = false,
}: DemoBannerProps) {
  const currentPersona = personas.find((p) => p.key === activePersonaKey);

  return (
    <div
      className="bg-deep-navy text-on-navy border-b border-white/10"
      role="region"
      aria-label="Demo environment controls"
    >
      <div className="max-w-7xl mx-auto px-4 sm:px-6 py-2 flex flex-wrap items-center justify-between gap-3 text-xs">
        <div className="flex flex-wrap items-center gap-2.5">
          <span className="inline-flex items-center gap-1.5 font-semibold tracking-wide text-white">
            <ShieldAlert className="h-3.5 w-3.5 text-sky-blue shrink-0" aria-hidden="true" />
            Demo — not a real product
          </span>

          {preview ? (
            <span className="inline-flex items-center gap-1 rounded-full bg-warning-container text-on-warning-container px-2.5 py-0.5 font-semibold">
              <Eye className="h-3 w-3" aria-hidden="true" />
              Preview mode
            </span>
          ) : null}

          {aiGenerated ? (
            <span className="inline-flex items-center gap-1 rounded-full bg-teal/20 text-teal-container border border-teal/40 px-2.5 py-0.5 font-medium">
              <Sparkles className="h-3 w-3 text-teal" aria-hidden="true" />
              AI-generated
            </span>
          ) : null}

          {sandboxState ? (
            <span className="hidden md:inline-flex items-center text-on-navy-muted font-mono tabular-nums">
              Sandbox changes: {sandboxState.changed_records}/{sandboxState.max_changed_records}
            </span>
          ) : null}
        </div>

        {(personas.length > 0 || onReset) && (
          <div className="flex flex-wrap items-center gap-2.5">
            {personas.length > 0 && onPersonaChange ? (
              <label className="inline-flex items-center gap-1.5 text-on-navy-muted">
                <UserCheck className="h-3.5 w-3.5 text-sky-blue" aria-hidden="true" />
                <span className="sr-only">Active persona</span>
                <select
                  aria-label="Active persona"
                  value={activePersonaKey ?? ""}
                  onChange={(e) => onPersonaChange(e.target.value)}
                  className="bg-surface-navy-hover text-white border border-white/20 rounded-sm px-2 py-1 text-xs font-medium focus:outline-none focus:ring-2 focus:ring-sky-blue"
                >
                  {!activePersonaKey ? (
                    <option value="" disabled>
                      Select persona
                    </option>
                  ) : null}
                  {personas.map((persona) => (
                    <option key={persona.key} value={persona.key}>
                      {persona.name} ({persona.role_label})
                    </option>
                  ))}
                </select>
                {currentPersona ? (
                  <span
                    className="h-2.5 w-2.5 rounded-full border border-white/40 shrink-0"
                    style={{ backgroundColor: currentPersona.avatar_color }}
                    aria-hidden="true"
                  />
                ) : null}
              </label>
            ) : null}

            {onReset ? (
              <button
                type="button"
                onClick={onReset}
                disabled={resetting}
                className="inline-flex items-center gap-1.5 rounded-sm bg-white/10 hover:bg-white/20 disabled:opacity-50 text-white px-2.5 py-1 font-semibold transition-colors focus:outline-none focus:ring-2 focus:ring-sky-blue"
              >
                <RotateCcw className={`h-3 w-3 ${resetting ? "animate-spin" : ""}`} aria-hidden="true" />
                {resetting ? "Resetting..." : "Reset demo"}
              </button>
            ) : null}
          </div>
        )}
      </div>
    </div>
  );
}
