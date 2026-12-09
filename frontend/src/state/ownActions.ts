/**
 * How long, after this device sends the request to launch a mode, a change of the mode counts as its own: the babyphone
 * writes its new mode a moment after it received the request, and the stream may bring the new state before the answer
 * to the request does.
 */
export const OWN_ACTION_MS = 5_000;

/** The instant (ms, the clock of the phone) of the last mode launched from this device; `null` before the first. */
let lastOwnModeActionAt: number | null = null;

/**
 * Notes that this device is launching a mode (the Sieste or the Surveillance, or ending it): the change of the mode that
 * follows is its own, and the screens must not announce it as coming from another device. Call it when the request is
 * sent, not when its answer comes: the stream can bring the new state first. `now` is the time the request is sent, in ms
 * (`Date.now()`).
 */
export function noteOwnModeAction(now: number): void {
  lastOwnModeActionAt = now;
}

/**
 * Whether a change of the mode seen at `now` (ms) is this device's own: it happens in the `OWN_ACTION_MS` that follow
 * its last action. An instant before the action (a clock that was set back) is not covered.
 */
export function isOwnModeChange(now: number): boolean {
  if (lastOwnModeActionAt === null) {
    return false;
  }
  const elapsed = now - lastOwnModeActionAt;
  return elapsed >= 0 && elapsed < OWN_ACTION_MS;
}

/** Forgets the actions of this device: for the tests only, which share this module for as long as a file runs. */
export function resetOwnModeActionsForTests(): void {
  lastOwnModeActionAt = null;
}
