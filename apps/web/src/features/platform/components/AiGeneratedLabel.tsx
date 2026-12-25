import { Sparkles } from "lucide-react";
import { useLoadedConfig } from "../config-context";

/** The "AI-generated" marker. Text comes from `GET /config` `texts.ai_generated_label` and is never reworded. */
export function AiGeneratedLabel() {
  const { texts } = useLoadedConfig();
  return (
    <span className="inline-flex items-center gap-1 rounded-full bg-tertiary-container px-2 py-0.5 font-label text-label-sm text-on-tertiary-container">
      <Sparkles className="h-3 w-3" aria-hidden="true" />
      {texts.ai_generated_label}
    </span>
  );
}
