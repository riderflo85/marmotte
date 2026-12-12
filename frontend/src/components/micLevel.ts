/** The level of the quietest sound the gauge of the microphone shows, in dBFS: the gauge is empty from there down. */
export const GAUGE_MIN_DB = -60;

/** The level of the loudest sound the gauge of the microphone shows, in dBFS (full scale): the gauge is full from there up. */
export const GAUGE_MAX_DB = 0;

/**
 * How long the test of the microphone waits before it asks again, when the babyphone says its detection started to
 * listen less than 30 s ago (`detection_starting`): the app asks again by itself, the parent does not have to press.
 */
export const MIC_TEST_RETRY_MS = 3_000;

/**
 * How full the gauge of the microphone is, from 0 to 100: -60 dB is empty, 0 dB is full, and a level out of that range
 * stays at its end. No level (the detection does not give one) is an empty gauge.
 */
export function levelPercent(levelDb: number | null): number {
  if (levelDb === null || Number.isNaN(levelDb)) {
    return 0;
  }
  const fraction = (levelDb - GAUGE_MIN_DB) / (GAUGE_MAX_DB - GAUGE_MIN_DB);
  return Math.min(100, Math.max(0, fraction * 100));
}
