import { CloudOff, Sparkles } from "lucide-react";
import { useEffect, useState } from "react";
import { Alert } from "@/components/ui/Alert";
import { formatDate } from "../format";
import { useLoadedConfig } from "../config-context";

const LIMITED = new Set(["degrade_1", "degrade_2", "essential_only"]);

/** Shown while the monthly AI budget limits AI features. Level and date come from `/config`; no amounts are exposed. */
export function AiBudgetBanner() {
  const { features } = useLoadedConfig();
  const level = features.ai_budget_level;
  if (!level || !LIMITED.has(level)) return null;
  const until = features.ai_paused_until ? ` until ${formatDate(features.ai_paused_until)}` : "";
  return (
    <Alert tone="warning" title={level === "essential_only" ? "AI features are paused" : "AI features are limited"} className="rounded-none border-x-0 border-t-0">
      <span className="inline-flex items-center gap-1.5">
        <Sparkles className="h-4 w-4" aria-hidden="true" />
        {level === "essential_only" ? "AI assistance is unavailable" : "Some AI assistance is reduced"}
        {until}. Everything else keeps working.
      </span>
    </Alert>
  );
}

/** Appears when the browser reports no connection, and clears when it is back. */
export function OfflineBanner() {
  const [online, setOnline] = useState(() => navigator.onLine);
  useEffect(() => {
    const on = () => setOnline(true);
    const off = () => setOnline(false);
    window.addEventListener("online", on);
    window.addEventListener("offline", off);
    return () => {
      window.removeEventListener("online", on);
      window.removeEventListener("offline", off);
    };
  }, []);
  if (online) return null;
  return (
    <Alert tone="warning" title="You're offline" className="rounded-none border-x-0 border-t-0">
      <span className="inline-flex items-center gap-1.5">
        <CloudOff className="h-4 w-4" aria-hidden="true" />
        Changes can't be saved until your connection is back.
      </span>
    </Alert>
  );
}
