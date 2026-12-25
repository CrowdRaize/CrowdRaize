import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useChannel } from "@/features/deals/realtime";
import type { SocketState } from "@/features/deals/realtime";
import { useAuthStore } from "@/stores/auth";
import { adminAudit, adminAuditVerify, adminContracts, adminVerifications, getFounderDashboard, getInvestorDashboard } from "./api";

export const k = { founder: ["dashboards", "founder"] as const, investor: ["dashboards", "investor"] as const };

export const useFounderDashboard = () => useQuery({ queryKey: k.founder, queryFn: getFounderDashboard });
export const useInvestorDashboard = () => useQuery({ queryKey: k.investor, queryFn: getInvestorDashboard });

/**
 * The server pushes `dashboard.invalidate` on `dashboard:{userId}` when something that feeds the dashboard changes
 * (a payment, a deal, a contract state). We refetch the whole dashboard: it is one cached call, and sections are not
 * separate endpoints.
 */
export function useDashboardLive(role: "founder" | "investor"): SocketState {
  const qc = useQueryClient();
  const id = useAuthStore((s) => s.me?.id);
  const refetch = () => void qc.invalidateQueries({ queryKey: k[role] });
  return useChannel(id ? `dashboard:${id}` : null, (e) => e.type === "dashboard.invalidate" && refetch(), refetch).state;
}

/** Admin sections refresh every minute; there is no admin push channel. A section the admin has no permission for is never requested. */
const MINUTE = 60_000;
export const useAdminContracts = (enabled: boolean) => useQuery({ queryKey: ["dashboards", "admin", "contracts"], queryFn: adminContracts, enabled, refetchInterval: MINUTE });
export const useAdminVerifications = (enabled: boolean) => useQuery({ queryKey: ["dashboards", "admin", "verifications"], queryFn: adminVerifications, enabled, refetchInterval: MINUTE });
export const useAdminAudit = (enabled: boolean) => useQuery({ queryKey: ["dashboards", "admin", "audit"], queryFn: adminAudit, enabled, refetchInterval: MINUTE });
export const useAuditVerify = (enabled: boolean) => useQuery({ queryKey: ["dashboards", "admin", "audit-verify"], queryFn: adminAuditVerify, enabled, staleTime: 5 * MINUTE });
