import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { refreshOnce } from "@/lib/api";
import { WS_BASE_URL } from "@/lib/env";
import { useAuthStore } from "@/stores/auth";
import * as api from "./api";
import { k, mergeMessage, mergeTerm } from "./hooks";
import type { AgentOutput, History, Message, Party, RoomEvent, Term, TermList, TermSheet } from "./types";

/** Close codes the gateway uses (apps/realtime/app/ws.py): 4401 expired token, 4403 not allowed, 4429 too many frames. */
const BAD_TOKEN = 4401;
const FORBIDDEN = 4403;

export type SocketState = "connecting" | "open" | "reconnecting" | "closed";

/** Opens `ws /ws/{channel}` with the access token as a sub-protocol, and reconnects with backoff until unmounted. */
export function useChannel(channel: string | null, onEvent: (e: RoomEvent) => void, onOpen?: () => void) {
  const [state, setState] = useState<SocketState>("connecting");
  const handler = useRef(onEvent);
  const opened = useRef(onOpen);
  const socket = useRef<WebSocket | null>(null);
  useEffect(() => {
    handler.current = onEvent;
    opened.current = onOpen;
  });

  useEffect(() => {
    if (!channel) return;
    let stopped = false;
    let attempt = 0;
    let timer: ReturnType<typeof setTimeout> | undefined;

    const connect = () => {
      const token = useAuthStore.getState().accessToken;
      if (!token) return setState("closed");
      const ws = new WebSocket(`${WS_BASE_URL}/ws/${channel}`, ["bearer", token]);
      socket.current = ws;
      ws.onopen = () => {
        if (stopped) {
          ws.close();
          return;
        }
        attempt = 0;
        setState("open");
        opened.current?.();
      };
      ws.onmessage = (m) => {
        try {
          handler.current(JSON.parse(String(m.data)) as RoomEvent);
        } catch {
          /* ignore a frame we cannot read */
        }
      };
      ws.onclose = async (ev) => {
        if (stopped) return;
        if (ev.code === FORBIDDEN) return setState("closed");
        setState("reconnecting");
        if (ev.code === BAD_TOKEN && !(await refreshOnce())) return setState("closed");
        attempt += 1;
        timer = setTimeout(connect, Math.min(15_000, 500 * 2 ** attempt));
      };
    };
    connect();
    return () => {
      stopped = true;
      clearTimeout(timer);
      const ws = socket.current;
      socket.current = null;
      if (ws && ws.readyState === WebSocket.OPEN) ws.close();
    };
  }, [channel]);

  const send = (payload: Record<string, unknown>) => {
    if (socket.current?.readyState === WebSocket.OPEN) socket.current.send(JSON.stringify(payload));
  };
  return { state, send };
}

export type RoomLive = {
  state: SocketState;
  /** The other party is typing (clears itself after 4 s). */
  typing: boolean;
  /** The highest message `seq` the other party has read, or 0 when we have not heard yet. */
  theirReadSeq: number;
  /** An agent run that ended in an error, by code, until the next run. */
  agentError: string | null;
  sendTyping: () => void;
};

/**
 * Keeps the deal room's cache in step with the server. The shared channel `room:{id}` carries messages, terms, the
 * term sheet, summary and status; `room:{id}:party:{party}` carries only this party's private agent and positions.
 * Writes still go through REST, so a dropped socket never loses anything; on reconnect we fetch what we missed.
 */
export function useRoomLive(dealId: string, myParty: Party | undefined): RoomLive {
  const qc = useQueryClient();
  const [typing, setTyping] = useState(false);
  const [theirReadSeq, setTheirReadSeq] = useState(0);
  const [agentError, setAgentError] = useState<string | null>(null);
  const typingTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const lastTyping = useRef(0);

  const fillGap = async () => {
    const have = qc.getQueryData<History>(k.messages(dealId));
    if (!have) return;
    const gap = await api.getMessages(dealId, { after_seq: have.latest_seq });
    qc.setQueryData<History>(k.messages(dealId), (h) => gap.results.reduce<History | undefined>((acc, m) => mergeMessage(acc, m), h));
  };

  const shared = useChannel(
    `room:${dealId}`,
    (e) => {
      const d = e.data;
      switch (e.type) {
        case "sync.required":
          void fillGap();
          break;
        case "message.new":
        case "message.restored":
          qc.setQueryData<History>(k.messages(dealId), (h) => mergeMessage(h, d.message as Message));
          break;
        case "message.hidden":
          qc.setQueryData<History>(k.messages(dealId), (h) =>
            h ? { ...h, results: h.results.map((m) => (m.seq === d.seq ? { ...m, body: null, hidden: true } : m)) } : h,
          );
          break;
        case "typing":
          if (d.party !== myParty) {
            setTyping(true);
            clearTimeout(typingTimer.current);
            typingTimer.current = setTimeout(() => setTyping(false), 4000);
          }
          break;
        case "read":
          if (d.party !== myParty) setTheirReadSeq((s) => Math.max(s, Number(d.seq)));
          break;
        case "term.updated":
          qc.setQueryData<TermList>(k.terms(dealId), (l) => mergeTerm(l, d.term as Term));
          break;
        case "term.removed":
          qc.setQueryData<TermList>(k.terms(dealId), (l) => (l ? { ...l, terms: l.terms.filter((t) => t.key !== d.key) } : l));
          break;
        case "termsheet.updated":
          qc.setQueryData<TermSheet>(k.sheet(dealId), d.termsheet as TermSheet);
          break;
        case "summary.updated":
          void qc.invalidateQueries({ queryKey: k.summary(dealId) });
          void qc.invalidateQueries({ queryKey: k.one(dealId) }); // `has_summary` may have just turned true
          break;
        case "offer.updated":
          void qc.invalidateQueries({ queryKey: k.offers(dealId) });
          void qc.invalidateQueries({ queryKey: k.one(dealId) });
          void qc.invalidateQueries({ queryKey: k.terms(dealId) });
          void qc.invalidateQueries({ queryKey: k.sheet(dealId) });
          break;
        case "deal.updated":
          void qc.invalidateQueries({ queryKey: k.one(dealId) });
          void qc.invalidateQueries({ queryKey: k.offers(dealId) });
          void qc.invalidateQueries({ queryKey: k.terms(dealId) });
          void qc.invalidateQueries({ queryKey: k.list });
          break;
      }
    },
    () => void fillGap(),
  );

  useChannel(myParty ? `room:${dealId}:party:${myParty}` : null, (e) => {
    if (e.type === "agent.output") {
      setAgentError(null);
      const incoming = (e.data.outputs as AgentOutput[]) ?? [];
      qc.setQueryData<{ results: AgentOutput[]; next_cursor: string | null }>(k.outputs(dealId), (p) =>
        p ? { ...p, results: [...incoming.filter((o) => !p.results.some((x) => x.id === o.id)), ...p.results] } : p,
      );
      void qc.invalidateQueries({ queryKey: k.outputs(dealId) });
    } else if (e.type === "agent.failed") {
      setAgentError(String(e.data.code ?? "internal_error"));
    } else if (e.type === "legal.risk_ready") {
      void qc.invalidateQueries({ queryKey: [...k.one(dealId), "legal"] });
    } else if (e.type === "positions.updated") {
      void qc.invalidateQueries({ queryKey: k.positions(dealId) });
    }
  });

  useEffect(() => () => clearTimeout(typingTimer.current), []);

  return {
    state: shared.state,
    typing,
    theirReadSeq,
    agentError,
    sendTyping: () => {
      if (Date.now() - lastTyping.current < 3000) return;
      lastTyping.current = Date.now();
      shared.send({ type: "typing" });
    },
  };
}
