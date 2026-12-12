import { useLayoutEffect, useSyncExternalStore } from "react";

/** How many `LiveView`s are mounted now: the banners of the app say nothing a live on the screen already says. */
let shown = 0;

/** The parties to tell when the count goes between none and some: the components that read `useLiveViewShown`. */
const listeners = new Set<() => void>();

function notify(): void {
  for (const listener of [...listeners]) {
    listener();
  }
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

/**
 * Called by the live while it is on the screen: it counts as shown from its first render to its removal. The effect
 * runs before the browser paints, so that the banners that give way to the live never show beside it for a frame.
 *
 * https://react.dev/reference/react/useLayoutEffect
 */
export function useRegisterLiveView(): void {
  useLayoutEffect(() => {
    shown += 1;
    notify();
    return () => {
      shown -= 1;
      notify();
    };
  }, []);
}

/**
 * Whether a live is on the screen (the live of `/live`, of the wide screen, of the framing of the setup). The live
 * shows the connection problem over its image, so the banners of the app must not say it a second time.
 *
 * https://react.dev/reference/react/useSyncExternalStore
 */
export function useLiveViewShown(): boolean {
  return useSyncExternalStore(subscribe, () => shown > 0);
}
