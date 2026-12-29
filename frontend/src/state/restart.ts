import { Mode } from "../api/generated";
import type { StreamStatus } from "./stateStream.ts";

/** How long « Le babyphone redémarre… » is said at most, when nothing shows that the restart is over. */
export const RESTART_MAX_MS = 180_000;

/** A restart that was asked, as last seen. */
export type RestartWatch = {
  /** When it was asked (`steadyNow`). */
  since: number;
  /** The mode of the last state seen. */
  mode: Mode | undefined;
  /** The status of the stream when last seen. */
  status: StreamStatus;
  /** Whether the stream was cut since: it left `live`, or went silent. */
  cut: boolean;
};

export function watchRestart(since: number, mode: Mode | undefined, status: StreamStatus): RestartWatch {
  return { since, mode, status, cut: false };
}

/**
 * The watch after what is seen at `now`, the same object if nothing changed, or `null` once the restart is over: the
 * mode passes to `starting`, or a state comes after a cut of the stream (the silent surveillance never goes through
 * `starting`), or `RESTART_MAX_MS` have gone by.
 */
export function followRestart(
  watch: RestartWatch,
  now: number,
  mode: Mode | undefined,
  status: StreamStatus,
): RestartWatch | null {
  const cut = watch.cut || status === "silent" || (watch.status === "live" && status !== "live");
  const startsAgain = mode === Mode.STARTING && watch.mode !== Mode.STARTING;
  if (startsAgain || (cut && status === "live") || now - watch.since >= RESTART_MAX_MS) {
    return null;
  }
  return mode === watch.mode && status === watch.status && cut === watch.cut ? watch : { ...watch, mode, status, cut };
}
