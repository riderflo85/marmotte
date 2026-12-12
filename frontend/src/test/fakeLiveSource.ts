import type { LiveSnapshot } from "../live/session.ts";
import type { LiveSource } from "../live/useLiveSession.ts";
import { FakeMediaStream } from "./fakeWebRtc.ts";

/** What `fakeLiveSource` gives: what a screen reads of a live, and the way for a test to change it. */
export type FakeLiveSource = LiveSource & {
  /** Changes the fields given, and tells whoever listens, as a session does at each change. */
  set(changes: Partial<LiveSnapshot>): void;
};

/** A stream for the video element of a test: it carries nothing. */
export function fakeStream(): MediaStream {
  return new FakeMediaStream() as unknown as MediaStream;
}

/**
 * A live for the screens' tests, with no connection: it plays, with a stream, unless `initial` says otherwise. The test
 * moves it where it needs (`set({ status: "audio-only" })`, a trouble, a new stream).
 */
export function fakeLiveSource(initial: Partial<LiveSnapshot> = {}): FakeLiveSource {
  let snapshot: LiveSnapshot = {
    status: "playing",
    stream: fakeStream(),
    trouble: "none",
    troubleSince: null,
    ...initial,
  };
  const listeners = new Set<() => void>();
  return {
    snapshot: () => snapshot,
    subscribe(listener) {
      listeners.add(listener);
      return () => {
        listeners.delete(listener);
      };
    },
    set(changes) {
      snapshot = { ...snapshot, ...changes };
      for (const listener of [...listeners]) {
        listener();
      }
    },
  };
}
