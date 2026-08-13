"use client";
import { useCallback, useSyncExternalStore } from "react";

/**
 * Hydration-safe localStorage-backed preference.
 *
 * The server snapshot is always `null` (render the default), the first client
 * read returns the persisted value, and React swaps it in right after
 * hydration without a mismatch — useSyncExternalStore is built for exactly
 * this, so no load-in-effect + setState pass is needed. Writing through the
 * setter persists and re-renders every subscribed component for that key.
 */
const listeners = new Map<string, Set<() => void>>();
const cache = new Map<string, string | null>();

function read(key: string): string | null {
  if (!cache.has(key)) {
    try {
      cache.set(key, localStorage.getItem(key));
    } catch {
      cache.set(key, null);
    }
  }
  return cache.get(key) ?? null;
}

const readServer = () => null;

export function useLocalStoragePref(key: string): [string | null, (value: string) => void] {
  const subscribe = useCallback(
    (cb: () => void) => {
      let set = listeners.get(key);
      if (!set) {
        set = new Set();
        listeners.set(key, set);
      }
      set.add(cb);
      return () => {
        set.delete(cb);
      };
    },
    [key]
  );
  const getSnapshot = useCallback(() => read(key), [key]);
  const value = useSyncExternalStore(subscribe, getSnapshot, readServer);

  const setValue = useCallback(
    (next: string) => {
      cache.set(key, next);
      try {
        localStorage.setItem(key, next);
      } catch {
        /* storage disabled — keep the in-memory value for this tab */
      }
      listeners.get(key)?.forEach((l) => l());
    },
    [key]
  );

  return [value, setValue];
}
