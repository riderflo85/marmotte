import { useCallback, useEffect, useMemo, useSyncExternalStore } from "react";

import { alarm as appAlarm, stateStream } from "../services.ts";
import { useBabyphoneState, useStreamSnapshot } from "../state/hooks.ts";
import type { StateStream } from "../state/stateStream.ts";
import type { AlarmController, AlarmSnapshot } from "./alarm.ts";
import { ScreenWakeLock } from "./wakeLock.ts";

/**
 * Tells `listener` when the device goes online or offline.
 *
 * https://developer.mozilla.org/en-US/docs/Web/API/Window/online_event
 * https://developer.mozilla.org/en-US/docs/Web/API/Window/offline_event
 */
function subscribeToOnline(listener: () => void): () => void {
  window.addEventListener("online", listener);
  window.addEventListener("offline", listener);
  return () => {
    window.removeEventListener("online", listener);
    window.removeEventListener("offline", listener);
  };
}

/**
 * Whether this device has a network, from `navigator.onLine` and its two events. `false` is sure (no network at all);
 * `true` proves nothing (a Wi-Fi without internet, or a babyphone out of reach, are `true`).
 *
 * https://developer.mozilla.org/en-US/docs/Web/API/Navigator/onLine
 * https://react.dev/reference/react/useSyncExternalStore
 */
export function useOnline(): boolean {
  return useSyncExternalStore(subscribeToOnline, () => navigator.onLine);
}

/**
 * Whether the page is in front (`true`) or in the background (`false`: another app, a locked screen, another tab),
 * from `document.visibilityState` and its event. `page` is the document of the app; a test gives its own.
 *
 * https://developer.mozilla.org/en-US/docs/Web/API/Document/visibilityState
 * https://developer.mozilla.org/en-US/docs/Web/API/Document/visibilitychange_event
 * https://react.dev/reference/react/useSyncExternalStore
 */
export function usePageVisible(page: Document = document): boolean {
  // `subscribe` must keep its identity while the page is the same, or React would subscribe again at each render.
  const subscribe = useCallback(
    (listener: () => void) => {
      page.addEventListener("visibilitychange", listener);
      return () => page.removeEventListener("visibilitychange", listener);
    },
    [page],
  );
  return useSyncExternalStore(subscribe, () => page.visibilityState === "visible");
}

/**
 * Whether the babyphone counts as silent for `diagnose` (`babyphoneSilent`): its stream said nothing for too long, or
 * it was never reached since the app opened and the read of its state failed (there is no stream message to wait for:
 * the cut shows at once, instead of "reconnecting" for ever). `stream` is the one of the app; a test gives its own.
 *
 * https://react.dev/reference/react/useSyncExternalStore
 */
export function useBabyphoneSilent(stream: StateStream = stateStream): boolean {
  const { status, reachedSinceOpening } = useStreamSnapshot(stream);
  const { isError } = useBabyphoneState();
  return status === "silent" || (!reachedSinceOpening && isError);
}

/**
 * The alarm of the app (`AlarmController.snapshot`), and `stop` to silence it until the babyphone speaks again.
 * `alarm` is the one of the app; a test gives its own.
 *
 * https://react.dev/reference/react/useSyncExternalStore
 */
export function useAlarm(alarm: AlarmController = appAlarm): AlarmSnapshot & { stop(): void } {
  // `subscribe` is a method that needs its object: a function of its own, stable while the alarm is the same.
  const subscribe = useCallback((listener: () => void) => alarm.subscribe(listener), [alarm]);
  const snapshot = useSyncExternalStore(subscribe, () => alarm.snapshot());
  return useMemo(() => ({ ...snapshot, stop: () => alarm.stop() }), [snapshot, alarm]);
}

/**
 * Keeps the screen on while `active` is true (while the live is shown); the lock is released when it turns false or when
 * the component goes away. Where the browser has no Screen Wake Lock API, nothing happens.
 *
 * https://developer.mozilla.org/en-US/docs/Web/API/Screen_Wake_Lock_API
 * https://react.dev/reference/react/useEffect
 */
export function useScreenWakeLock(active: boolean): void {
  useEffect(() => {
    if (!active) {
      return;
    }
    const lock = new ScreenWakeLock();
    void lock.want(true);
    return () => {
      void lock.want(false);
    };
  }, [active]);
}
