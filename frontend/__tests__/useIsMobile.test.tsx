import { renderHook, act } from "@testing-library/react";
import { useIsMobile } from "@/hooks/useIsMobile";

function mockMatchMedia(matches: boolean) {
  const listeners: Array<(e: { matches: boolean }) => void> = [];
  const mql = {
    matches,
    media: "(max-width: 767px)",
    addEventListener: (_: string, cb: (e: { matches: boolean }) => void) => listeners.push(cb),
    removeEventListener: (_: string, cb: (e: { matches: boolean }) => void) => {
      const i = listeners.indexOf(cb);
      if (i >= 0) listeners.splice(i, 1);
    },
  };
  window.matchMedia = jest.fn().mockReturnValue(mql) as unknown as typeof window.matchMedia;
  return {
    fire: (m: boolean) => {
      // keep matches in sync with the event, like a real MediaQueryList — the hook re-reads it via getSnapshot
      mql.matches = m;
      listeners.forEach((cb) => cb({ matches: m }));
    },
    listeners
  };
}

test("reports mobile when viewport is narrow", () => {
  mockMatchMedia(true);
  const { result } = renderHook(() => useIsMobile());
  expect(result.current).toBe(true);
});

test("reports desktop and reacts to changes", () => {
  const { fire } = mockMatchMedia(false);
  const { result } = renderHook(() => useIsMobile());
  expect(result.current).toBe(false);
  act(() => fire(true));
  expect(result.current).toBe(true);
});

test("unsubscribes on unmount", () => {
  const { listeners } = mockMatchMedia(false);
  const { unmount } = renderHook(() => useIsMobile());
  expect(listeners.length).toBe(1);
  unmount();
  expect(listeners.length).toBe(0);
});
