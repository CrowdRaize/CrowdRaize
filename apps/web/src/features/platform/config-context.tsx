import { createContext, useContext, type ReactNode } from "react";
import { useConfig } from "./hooks";
import type { PublicConfig } from "./types";

const Ctx = createContext<PublicConfig | null>(null);

/** The public config, for components that sit under the app shell (which only renders once `/config` has loaded). */
export function ConfigProvider({ value, children }: { value: PublicConfig; children: ReactNode }) {
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useLoadedConfig(): PublicConfig {
  const v = useContext(Ctx);
  if (!v) throw new Error("useLoadedConfig must be used inside the app shell");
  return v;
}

export { useConfig };
