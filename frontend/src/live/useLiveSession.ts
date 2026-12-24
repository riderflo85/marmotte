import { useCallback, useEffect, useRef, useState, useSyncExternalStore } from "react";

import { CameraStatus } from "../api/generated";
import { usePageVisible } from "../connection/hooks.ts";
import { useBabyphoneState, usePairing } from "../state/hooks.ts";
import { defaultLiveDeps, LiveSession, type LiveSnapshot } from "./session.ts";

/** What a screen needs to show a live: its snapshot and a way to hear of its changes (a `LiveSession` has both). */
export type LiveSource = Pick<LiveSession, "snapshot" | "subscribe">;

/**
 * What the live is now (`LiveSession.snapshot`), and drawn again at each change.
 *
 * https://react.dev/reference/react/useSyncExternalStore
 */
export function useLiveSnapshot(session: LiveSource): LiveSnapshot {
  // `subscribe` is a method that needs its object: a function of its own, stable while the session is the same.
  const subscribe = useCallback((listener: () => void) => session.subscribe(listener), [session]);
  return useSyncExternalStore(subscribe, () => session.snapshot());
}

/**
 * The live of the babyphone for a screen: one session for as long as the screen lives, open while `active` is true and
 * the app is in front, closed otherwise (a screen that is left, an app in the background, a locked phone: the live goes
 * with them, since it keeps the camera on and empties the battery). When the app comes back to the front, a new live
 * opens.
 *
 * A live that plays the sound alone looks for the image again when the state of the babyphone says the camera works
 * (`cameraIsBack`). That is read on the level, not on the change: the camera may come back while the live is still
 * trying, before it knows it has no image. It is asked **once per episode** of a camera that is `ok` (a span in
 * which the state says `ok` without a break): if the live is sound only again, it stays so until the camera leaves
 * `ok` and comes back. Each try that is abandoned stays listed by go2rtc for about 30 s: a live that went on asking
 * every few seconds (the state says `ok`, the relay says no video) would pile them up.
 *
 * https://react.dev/reference/react/useEffect
 * https://developer.mozilla.org/en-US/docs/Web/API/Document/visibilitychange_event
 */
export function useLiveSession(active: boolean): LiveSession {
  // `defaultLiveDeps()`: the connection and the stream of the browser, and the relay of the babyphone.
  const [session] = useState(() => new LiveSession(defaultLiveDeps()));
  const visible = usePageVisible();
  const removed = usePairing() === "unpaired";
  // A removed device has no live, at once: the screen that replaces this one may take time, or never load on a bad
  // network, and the image and the sound go from go2rtc to the phone, past the refusals of the API.
  const open = active && visible && !removed;
  useEffect(() => {
    if (!open) {
      return;
    }
    session.open();
    return () => session.close();
  }, [session, open]);

  const { state } = useBabyphoneState();
  const cameraOk = state?.camera.status === CameraStatus.OK;
  const { status } = useLiveSnapshot(session);
  // Whether this episode of a camera that is `ok` has already had its one `cameraIsBack()`; it starts again when the
  // camera leaves `ok`. The ref lives as long as the session (one per component).
  const askedInEpisode = useRef(false);
  useEffect(() => {
    if (!cameraOk) {
      askedInEpisode.current = false;
    } else if (status === "audio-only" && !askedInEpisode.current) {
      askedInEpisode.current = true;
      session.cameraIsBack();
    }
  }, [session, cameraOk, status]);

  return session;
}
