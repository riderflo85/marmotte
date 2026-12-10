/** The shortest pause after an alert, in s (the babyphone refuses less: `ANTI_BURST_PAUSE_MIN_S` of the back). */
export const ANTI_BURST_PAUSE_MIN_S = 30;

/** The longest pause after an alert, in s (the babyphone refuses more: `ANTI_BURST_PAUSE_MAX_S` of the back). */
export const ANTI_BURST_PAUSE_MAX_S = 600;

/** The shortest countdown of the Sieste, in s (the babyphone refuses less: `COUNTDOWN_MIN_S` of the back). */
export const COUNTDOWN_MIN_S = 5;

/** The longest countdown of the Sieste, in s (the babyphone refuses more: `COUNTDOWN_MAX_S` of the back). */
export const COUNTDOWN_MAX_S = 300;

/**
 * The duration the parent typed: a whole number of seconds from `min` to `max`, or `null` (empty, not whole, out of
 * the bounds). The app checks it before it sends it: the babyphone would refuse it anyway (422), with no sentence the
 * parent could read.
 */
export function parseWholeSeconds(text: string, min: number, max: number): number | null {
  if (!/^\d+$/.test(text.trim())) {
    return null;
  }
  const seconds = Number(text);
  return seconds >= min && seconds <= max ? seconds : null;
}
