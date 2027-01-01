/**
 * Which stocks the signed-in user follows, shared by every Follow button.
 *
 * One request for the whole feed rather than one per card, and one answer:
 * a stock followed on its card reads as followed on its technical page too.
 */
import { useEffect, useState } from "react";
import { watchlistApi } from "../api/client";
import { useAppSelector } from "../store";

let owner: number | null = null;
let symbols: Set<string> | null = null;
let loading: Promise<void> | null = null;
const listeners = new Set<() => void>();

const emit = () => listeners.forEach((l) => l());

function load(userId: number) {
  if (owner !== userId) {
    owner = userId;
    symbols = null;
    loading = null;
  }
  if (symbols || loading) return;
  loading = watchlistApi.getWatchlist()
    .then((items) => {
      if (owner !== userId) return;
      symbols = new Set(items.map((i) => i.symbol));
      emit();
    })
    .catch(() => { /* unknown: the button still offers Follow */ })
    .finally(() => { loading = null; });
}

/** Record a change made on this device, so buttons agree without a reload. */
export function setFollowed(symbol: string, on: boolean) {
  if (!symbols) return;
  symbols = new Set(symbols);
  if (on) symbols.add(symbol);
  else symbols.delete(symbol);
  emit();
}

/** The followed stocks, or null while they are not known. */
function useFollowed(): Set<string> | null {
  const userId = useAppSelector((s) => s.auth.user?.id ?? null);
  const [, bump] = useState(0);
  useEffect(() => {
    const l = () => bump((n) => n + 1);
    listeners.add(l);
    if (userId !== null) load(userId);
    return () => { listeners.delete(l); };
  }, [userId]);
  return userId !== null && owner === userId ? symbols : null;
}

export function useIsFollowed(symbol: string): boolean {
  return !!useFollowed()?.has(symbol);
}

/** Those of these stocks that are not followed. Null: not known yet. */
export function useNotFollowed(names: string[]): string[] | null {
  const mine = useFollowed();
  return mine && names.filter((s) => !mine.has(s));
}

/** Known to follow nothing yet: someone to tell what following is for. */
export function useFollowsNone(): boolean {
  return useFollowed()?.size === 0;
}
