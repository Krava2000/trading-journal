"use client";
import { useSyncExternalStore } from "react";

const QUERY = "(max-width: 767px)"; // below Tailwind's md

function subscribe(cb: () => void) {
  const mql = window.matchMedia(QUERY);
  mql.addEventListener("change", cb);
  return () => mql.removeEventListener("change", cb);
}

const getSnapshot = () => window.matchMedia(QUERY).matches;
const getServerSnapshot = () => false;

/** True below 768px. False on the server / first client render — use only to
 *  gate BEHAVIOR (drag handlers, split panes, stored sizes), never to switch
 *  server-rendered markup: layout differences belong in Tailwind classes. */
export function useIsMobile(): boolean {
  return useSyncExternalStore(subscribe, getSnapshot, getServerSnapshot);
}
