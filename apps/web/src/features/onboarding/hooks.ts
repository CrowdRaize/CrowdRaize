import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { reloadMe } from "@/lib/session";
import * as api from "./api";
import type { ProfileValues, StepKey } from "./types";

export const k = { state: ["onboarding", "state"] as const, profile: ["onboarding", "profile"] as const, elig: ["onboarding", "eligibility"] as const, verification: ["onboarding", "verification"] as const };

export const useWizardState = () => useQuery({ queryKey: k.state, queryFn: api.getState });
export const useProfile = () => useQuery({ queryKey: k.profile, queryFn: api.getProfile });
export const useEligibility = () => useQuery({ queryKey: k.elig, queryFn: api.getEligibility });
/** 404 means no case yet (not an error for this page). Polls while a case is waiting on the automatic checks. */
export const useVerification = (enabled = true) =>
  useQuery({
    queryKey: k.verification,
    queryFn: api.getVerification,
    enabled,
    retry: false,
    refetchInterval: (q) => (q.state.data && ["submitted", "auto_passed", "needs_review"].includes(q.state.data.status) ? 8000 : false),
  });

/** Save the fields, then mark the step done. The new `next_step` comes back in `/auth/me`, so it is reloaded for the router. */
export function useSaveStep() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (v: { key: Exclude<StepKey, "identity" | "cv">; values: ProfileValues }) => {
      if (Object.keys(v.values).length) await api.patchProfile(v.values);
      await api.completeStep(v.key);
      return reloadMe();
    },
    onSettled: () => Promise.all([qc.invalidateQueries({ queryKey: k.profile }), qc.invalidateQueries({ queryKey: k.state }), qc.invalidateQueries({ queryKey: k.elig })]),
  });
}

export function useSubmitVerification() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: Parameters<typeof api.submitVerification>[0]) => {
      const c = await api.submitVerification(body);
      await reloadMe();
      return c;
    },
    onSuccess: () => Promise.all([qc.invalidateQueries({ queryKey: k.verification }), qc.invalidateQueries({ queryKey: k.state })]),
  });
}
