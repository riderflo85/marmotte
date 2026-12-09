import { useCallback, useSyncExternalStore } from "react";

/**
 * The screens that get the state and the live side by side (a tablet, a PC): wide enough **and** tall enough, which
 * leaves out a phone turned sideways (wide, but low): it shows the live alone, in full screen.
 */
export const WIDE_QUERY = "(min-width: 900px) and (min-height: 600px)";

/**
 * Whether the screen matches a CSS media query, and follows it when it changes (a tablet turned, a window resized).
 * Where the browser has no `matchMedia`, nothing matches.
 *
 * https://developer.mozilla.org/en-US/docs/Web/API/Window/matchMedia
 * https://developer.mozilla.org/en-US/docs/Web/API/MediaQueryList/change_event
 * https://react.dev/reference/react/useSyncExternalStore
 */
export function useMediaQuery(query: string): boolean {
  // `subscribe` must keep its identity while the query is the same, or React would subscribe again at each render.
  const subscribe = useCallback(
    (listener: () => void) => {
      if (typeof window.matchMedia !== "function") {
        return () => {};
      }
      const list = window.matchMedia(query);
      list.addEventListener("change", listener);
      return () => list.removeEventListener("change", listener);
    },
    [query],
  );
  return useSyncExternalStore(
    subscribe,
    () => typeof window.matchMedia === "function" && window.matchMedia(query).matches,
  );
}
