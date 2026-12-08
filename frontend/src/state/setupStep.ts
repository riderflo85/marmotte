/** The steps of the setup, in order: the framing of the camera, the microphone test, the choice of the mode. */
export const SETUP_STEPS = ["framing", "mic", "mode"] as const;

/** One step of the setup: the `step` address parameter of `/setup`. */
export type SetupStep = (typeof SETUP_STEPS)[number];

/**
 * Reads the address parameters of `/setup`: the step, or the first one when it is missing or unknown.
 *
 * https://tanstack.com/router/latest/docs/framework/react/guide/search-params#validating-search-params
 */
export function validateSetupSearch(search: Record<string, unknown>): { step: SetupStep } {
  const step = SETUP_STEPS.find((candidate) => candidate === search.step);
  return { step: step ?? SETUP_STEPS[0] };
}
