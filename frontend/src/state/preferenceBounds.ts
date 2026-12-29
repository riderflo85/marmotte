/** The shortest pause after an alert, in s (the babyphone refuses less: `ANTI_BURST_PAUSE_MIN_S` of the back). */
export const ANTI_BURST_PAUSE_MIN_S = 30;

/** The longest pause after an alert, in s (the babyphone refuses more: `ANTI_BURST_PAUSE_MAX_S` of the back). */
export const ANTI_BURST_PAUSE_MAX_S = 600;

/** The shortest countdown of the Sieste, in s (the babyphone refuses less: `COUNTDOWN_MIN_S` of the back). */
export const COUNTDOWN_MIN_S = 5;

/** The longest countdown of the Sieste, in s (the babyphone refuses more: `COUNTDOWN_MAX_S` of the back). */
export const COUNTDOWN_MAX_S = 300;

/** The lowest correction of the temperature, in °C (the babyphone refuses less). */
export const TEMPERATURE_OFFSET_MIN_C = -5;

/** The highest correction of the temperature, in °C (the babyphone refuses more). */
export const TEMPERATURE_OFFSET_MAX_C = 5;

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

/**
 * The correction the parent typed: a number from `min` to `max` with one decimal at most, after a comma or a point, with
 * « + » or a minus before it (« - », « − » U+2212, « – » U+2013), spaced or not; `null` for anything else.
 */
export function parseOffset(text: string, min: number, max: number): number | null {
  const match = /^([+−–-]?)\s*(\d+(?:[.,]\d)?)$/.exec(text.trim());
  if (match === null) {
    return null;
  }
  const [, sign, digits] = match;
  const offset = Number(digits.replace(",", ".")) * (sign === "" || sign === "+" ? 1 : -1);
  return offset >= min && offset <= max ? offset : null;
}
