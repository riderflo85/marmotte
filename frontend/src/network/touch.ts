/** The least time between two reports of a touch. */
export const TOUCH_EVERY_MS = 30_000;

/** A gesture of the parent: a finger or a mouse button, and a key. */
// https://developer.mozilla.org/en-US/docs/Web/API/Element/pointerdown_event
// https://developer.mozilla.org/en-US/docs/Web/API/Element/keydown_event
const GESTURES = ["pointerdown", "keydown"];

/**
 * Tells the babyphone that the screen is touched, at most once every `TOUCH_EVERY_MS`: it keeps the setup Wi-Fi open
 * for a parent who is there. A report that fails says nothing. Gives the function that stops the reports.
 */
export function startTouchReports(
  send: () => Promise<unknown>,
  { target, now }: { target: EventTarget; now: () => number },
): () => void {
  let reportedAt = -Infinity;
  const report = () => {
    if (now() - reportedAt >= TOUCH_EVERY_MS) {
      reportedAt = now();
      send().catch(() => {});
    }
  };
  for (const gesture of GESTURES) {
    target.addEventListener(gesture, report);
  }
  return () => {
    for (const gesture of GESTURES) {
      target.removeEventListener(gesture, report);
    }
  };
}
