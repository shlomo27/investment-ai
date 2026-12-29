/**
 * The stocks of the month, asked for once and shared by the screens: the list
 * itself, and whether this reader has it. Whoever does also gets the new way
 * of reading a chart (what happened, and what followed in the past) in place
 * of the old technical label. Until the list is open that is the admin alone.
 */
import { useEffect, useState } from "react";
import { MonthlyList, Situation, monthlyApi } from "../api/client";
import { useAppSelector } from "../store";

type State = { list: MonthlyList | null; failed: boolean };

let owner: number | null = null;
let state: State = { list: null, failed: false };
let loading: Promise<void> | null = null;
const listeners = new Set<() => void>();
const emit = () => listeners.forEach((l) => l());

// Last known answer, so that the tabs do not change their names a moment
// after every start. Only a convenience: the server decides.
const KEY = "monthly-list:";
const remember = (id: number, has: boolean) => { try { localStorage.setItem(KEY + id, has ? "1" : "0"); } catch { /* private window */ } };
const recall = (id: number) => { try { return localStorage.getItem(KEY + id) === "1"; } catch { return false; } };

export function loadMonthly(userId: number, again = false): Promise<void> {
  if (owner !== userId) { owner = userId; state = { list: null, failed: false }; loading = null; }
  if (loading) return loading;
  if (state.list && !again) return Promise.resolve();
  loading = monthlyApi.list()
    .then((list) => {
      if (owner !== userId || !Array.isArray(list?.stocks)) return;
      state = { list, failed: false };
      remember(userId, !!list.month);
    })
    .catch(() => { if (owner === userId) state = { ...state, failed: true }; })
    .finally(() => { loading = null; emit(); });
  return loading;
}

export function useMonthly(): State & { reload: () => void } {
  const userId = useAppSelector((s) => s.auth.user?.id ?? null);
  const [, bump] = useState(0);
  useEffect(() => {
    const l = () => bump((n) => n + 1);
    listeners.add(l);
    if (userId !== null) loadMonthly(userId);
    return () => { listeners.delete(l); };
  }, [userId]);
  const mine = userId !== null && owner === userId;
  return { ...(mine ? state : { list: null, failed: false }), reload: () => { if (userId !== null) { state = { ...state, failed: false }; emit(); loadMonthly(userId, true); } } };
}

export function useNewLook(): boolean {
  const userId = useAppSelector((s) => s.auth.user?.id ?? null);
  const { list } = useMonthly();
  return list ? !!list.month : userId !== null && recall(userId);
}

/** Where these stocks stand. Undefined: still loading. Null: not known. */
export function useSituations(symbols: string[], on = true): Record<string, Situation | null> {
  const key = on ? [...new Set(symbols)].sort().join(",") : "";
  const [got, setGot] = useState<Record<string, Situation | null>>({});
  useEffect(() => {
    if (!key) return;
    let alive = true;
    const names = key.split(",");
    const none = Object.fromEntries(names.map((s) => [s, null]));
    monthlyApi.situations(names).then((x) => { if (alive) setGot((o) => ({ ...o, ...none, ...x })); })
      .catch(() => { if (alive) setGot((o) => ({ ...none, ...o })); });
    return () => { alive = false; };
  }, [key]);
  return got;
}
