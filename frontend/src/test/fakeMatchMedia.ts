import { onTestFinished, vi } from "vitest";

/** What `stubMatchMedia` gives: the way to change what a query says in the middle of a test. */
export type FakeMatchMedia = {
  /** Makes `query` match (or not) from now on, and fires `change` on the lists of that query that are listened to. */
  set(query: string, matches: boolean): void;
  /** How many `change` listeners are on the lists of `query` now: a test checks that a component took its own off. */
  listenerCount(query: string): number;
};

/**
 * Gives the page a `window.matchMedia` that the test drives, for the rest of the current test, in place of the one of
 * jsdom: a query matches when `initial` says so (`false` for the others), and `set` changes it. Call it inside the
 * test, before the app renders.
 *
 * https://developer.mozilla.org/en-US/docs/Web/API/Window/matchMedia
 * https://developer.mozilla.org/en-US/docs/Web/API/MediaQueryList/change_event
 */
export function stubMatchMedia(initial: Record<string, boolean> = {}): FakeMatchMedia {
  const matching = new Map(Object.entries(initial));
  const listeners = new Map<string, Set<() => void>>();
  vi.stubGlobal("matchMedia", (query: string) => ({
    media: query,
    get matches() {
      return matching.get(query) ?? false;
    },
    addEventListener(type: string, listener: () => void) {
      if (type === "change") {
        listeners.set(query, (listeners.get(query) ?? new Set()).add(listener));
      }
    },
    removeEventListener(type: string, listener: () => void) {
      if (type === "change") {
        listeners.get(query)?.delete(listener);
      }
    },
  }));
  onTestFinished(() => {
    vi.unstubAllGlobals();
  });
  return {
    set(query, matches) {
      matching.set(query, matches);
      for (const listener of [...(listeners.get(query) ?? [])]) {
        listener();
      }
    },
    listenerCount: (query) => listeners.get(query)?.size ?? 0,
  };
}
