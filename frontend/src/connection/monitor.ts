import type { QueryClient } from "@tanstack/react-query";

import { Mode, type StateOut } from "../api/generated";
import { getStateQueryKey } from "../api/generated/@tanstack/react-query.gen";
import { isInService } from "../state/babyphone.ts";
import type { PairingStore } from "../state/pairing.ts";
import { SUSPENDED_GAP_MS, type StateStream } from "../state/stateStream.ts";
import type { AlarmController } from "./alarm.ts";

/** How often the alarm is told what the app sees. */
const TICK_MS = 1_000;

/** What `startConnectionMonitor` takes: the parts of the app it watches, and the page and clock (tests give their own). */
export type ConnectionMonitorDeps = {
  /** The stream of states: its last contact, and the clock of its silence that the monitor restarts. */
  stream: StateStream;
  /** The alarm that the monitor feeds. */
  alarm: AlarmController;
  /** The cache of the answers: the last state it holds gives the service and the mode at the last contact. */
  queryClient: QueryClient;
  /** The pairing: a removed device has no service to watch, and its alarm stops at once. */
  pairing: Pick<PairingStore, "snapshot" | "subscribe">;
  /** The page whose visibility is watched (the browser's `document` by default). */
  doc?: Document;
  /** The clock of the phone in ms (`Date.now` by default). */
  now?: () => number;
};

/**
 * Feeds the alarm every second with what the app sees of its connection to the babyphone (no React), and watches the
 * page for its return to the front. It gives the function that stops it.
 *
 * Every second (and at each change of visibility, so that a page that is hidden stops ringing at once), it tells the
 * alarm:
 * - the last contact and whether the babyphone was reached since the app opened (the stream);
 * - the service and the mode at the last contact: the last state of the cache, which the stream wrote at that message;
 * - whether the page is visible, and since when.
 *
 * When the page comes back to the front, the time it spent hidden must not count as a silence (a parent who unlocks the
 * phone after hours would ring a false alarm, in the night, before the stream could answer): the monitor notes the
 * instant (`visibleSince`) and restarts the silence clock of the stream, which opens a new source (iOS often kills the
 * old one in the background). It must run after `stateStream.start()`: a stream that is not started ignores the restart.
 * A page that wakes from a freeze without having seen `visibilitychange` (a tick more than `SUSPENDED_GAP_MS` after the
 * previous one) is treated the same way for the alarm. A clock set back is not a freeze: the alarm goes on counting.
 *
 * https://developer.mozilla.org/en-US/docs/Web/API/Document/visibilitychange_event
 * https://developer.mozilla.org/en-US/docs/Web/API/Document/visibilityState
 */
export function startConnectionMonitor(deps: ConnectionMonitorDeps): () => void {
  const { stream, alarm, queryClient, pairing } = deps;
  const doc = deps.doc ?? document;
  const now = deps.now ?? (() => Date.now());
  // The instant the page was last seen coming to the front: the start of the app, if it opens visible. A page that opens
  // hidden does not use it until it becomes visible (the alarm is quiet while hidden), and `onVisibilityChange` sets it.
  let visibleSince = now();
  // The instant of the last tick, to see that the page slept (`SUSPENDED_GAP_MS`).
  let lastTickAt = visibleSince;

  const tick = (): void => {
    const tickAt = now();
    if (tickAt - lastTickAt > SUSPENDED_GAP_MS) {
      // The page was frozen (phone locked) and wakes up with its timer firing before `visibilitychange`, or with the
      // clock moved forward: the time it slept through is not a silence, as if the page had just come back to the
      // front. (The stream does the same for its own count.)
      visibleSince = tickAt;
    }
    lastTickAt = tickAt;
    const snapshot = stream.snapshot();
    // The last state of the cache is the one of the last message: the stream writes it there at each message.
    // https://tanstack.com/query/latest/docs/reference/QueryClient#queryclientgetquerydata
    const state = queryClient.getQueryData<StateOut>(getStateQueryKey());
    alarm.update({
      lastContactAt: snapshot.lastMessageAt,
      reachedSinceOpening: snapshot.reachedSinceOpening,
      inServiceAtLastContact: pairing.snapshot() !== "unpaired" && state !== undefined && isInService(state),
      maintenanceAtLastContact: state?.mode === Mode.MAINTENANCE,
      visible: doc.visibilityState === "visible",
      visibleSince,
    });
  };

  const onVisibilityChange = (): void => {
    if (doc.visibilityState === "visible") {
      visibleSince = now();
      stream.restartSilenceClock();
    }
    tick();
  };

  // https://developer.mozilla.org/en-US/docs/Web/API/Window/setInterval
  const timer = setInterval(tick, TICK_MS);
  doc.addEventListener("visibilitychange", onVisibilityChange);
  const unfollow = pairing.subscribe(tick);
  return () => {
    unfollow();
    clearInterval(timer);
    doc.removeEventListener("visibilitychange", onVisibilityChange);
  };
}
