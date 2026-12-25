import { useQueryClient } from "@tanstack/react-query";
import { useRef } from "react";
import { useChannel } from "@/features/deals/realtime";
import type { SocketState } from "@/features/deals/realtime";
import { k } from "./hooks";
import type { ContractDetail, ContractStateEvent } from "./types";

/**
 * Keeps one contract's workspace current through `contract:{id}`. Each message carries a `status_version`: a newer one
 * means refetch the contract and its history; an older or equal one is a duplicate. After a reconnect we refetch
 * anyway, since messages may have been missed while offline.
 */
export function useContractLive(id: string): SocketState {
  const qc = useQueryClient();
  const seen = useRef(0);
  const refetch = () => {
    void qc.invalidateQueries({ queryKey: k.one(id) });
    void qc.invalidateQueries({ queryKey: k.list });
  };
  const { state } = useChannel(
    `contract:${id}`,
    (e) => {
      if (e.type === "contract.draft_updated") {
        void qc.invalidateQueries({ queryKey: [...k.one(id), "draft"] });
        void qc.invalidateQueries({ queryKey: [...k.one(id), "versions"] });
        void qc.invalidateQueries({ queryKey: k.one(id) });
        return;
      }
      if (e.type !== "contract.state") return;
      const d = e.data as unknown as ContractStateEvent;
      const known = qc.getQueryData<ContractDetail>(k.one(id))?.status_version ?? 0;
      if (d.status_version <= Math.max(known, seen.current)) return;
      seen.current = d.status_version;
      refetch();
      void qc.invalidateQueries({ queryKey: k.history(id) });
      void qc.invalidateQueries({ queryKey: k.disputes(id) });
    },
    refetch,
  );
  return state;
}
