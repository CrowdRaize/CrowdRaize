import { api } from "@/lib/api";
import type { ContractSummary } from "@/features/contracts/types";
import type { AdminPage, AuditEntry, AuditVerify, FounderDashboard, InvestorDashboard, VerificationItem } from "./types";

export const getFounderDashboard = () => api<FounderDashboard>("/dashboards/founder");
export const getInvestorDashboard = () => api<InvestorDashboard>("/dashboards/investor");

// Admin reads (each needs an MFA admin session plus its own permission: contracts, kyc, audit).
export const adminContracts = () => api<AdminPage<ContractSummary>>("/contracts", { query: { limit: 100 } });
export const adminVerifications = () => api<AdminPage<VerificationItem>>("/admin/verifications", { query: { limit: 100 } });
export const adminAudit = () => api<AdminPage<AuditEntry>>("/admin/audit", { query: { limit: 20 } });
export const adminAuditVerify = () => api<AuditVerify>("/admin/audit/verify");
