import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { api } from "../api/client";
import { useSocketEvent } from "./SocketContext";

interface UnreadValue {
  /** Unread messages across all conversations. */
  total: number;
  /** Invitations waiting on the user (to answer, or as a team's creator to decide on) that they haven't seen yet. */
  invitations: number;
  refresh: () => void;
  refreshInvitations: () => void;
}

const UnreadContext = createContext<UnreadValue>({ total: 0, invitations: 0, refresh: () => undefined, refreshInvitations: () => undefined });

/** Polls a `{ total }` endpoint; only the latest request may set the value, so a slow response can't overwrite a newer one. */
function useCount(path: string): [number, () => void] {
  const [count, setCount] = useState(0);
  const seq = useRef(0);
  const refresh = useCallback(() => {
    const mine = ++seq.current;
    api
      .get<{ total: number }>(path)
      .then((r) => {
        if (mine === seq.current && typeof r?.total === "number") setCount(r.total);
      })
      .catch(() => undefined);
  }, [path]);
  useEffect(refresh, [refresh]);
  return [count, refresh];
}

/** Tracks the nav badges: unread messages and invitations needing action. */
export function UnreadProvider({ children }: { children: ReactNode }) {
  const [total, refresh] = useCount("/conversations/unread");
  const [invitations, refreshInvitations] = useCount("/invitations/count");

  useSocketEvent("message:new", refresh);
  useSocketEvent("message:updated", refresh);
  useSocketEvent("invitation:new", refreshInvitations);
  useSocketEvent("invitation:update", refreshInvitations);

  return <UnreadContext.Provider value={{ total, invitations, refresh, refreshInvitations }}>{children}</UnreadContext.Provider>;
}

export function useUnread(): UnreadValue {
  return useContext(UnreadContext);
}
