import { Mode, Service, type StateOut } from "../api/generated";

/**
 * Whether the parents launched a mode (the sieste or the silent surveillance), whatever the mode shows: after a reboot
 * the babyphone is `starting` but its service is kept, and the countdown of a sieste is `countdown`.
 */
export function isInService(state: StateOut): boolean {
  return state.service !== Service.NONE;
}

/**
 * The seconds left of a duration received at `receivedAt`: the value (in s) minus the time that passed since (in ms,
 * the clock of the phone), rounded up, never below zero and never above the value rounded up (if the clock was set back;
 * the babyphone sends floats, `29.4` gives at most `30`). `null` stays `null`: no countdown.
 *
 * The babyphone sends durations, not instants: its clock may differ from the phone's, so the app counts down itself.
 */
export function remainingSeconds(valueS: number | null, receivedAt: number, now: number): number | null {
  if (valueS === null) {
    return null;
  }
  const elapsedS = Math.max(0, now - receivedAt) / 1000;
  return Math.max(0, Math.ceil(valueS - elapsedS));
}

/**
 * Writes a whole number of seconds for a screen: « 45 s », « 1 min 30 », « 2 min ». From an hour on, the seconds are
 * dropped and the minutes have two digits: « 1 h », « 8 h 05 » (the age of a state that nothing renewed for hours).
 */
export function formatDuration(seconds: number): string {
  if (seconds < 60) {
    return `${seconds} s`;
  }
  const minutes = Math.floor(seconds / 60);
  if (minutes >= 60) {
    const hours = Math.floor(minutes / 60);
    const restMinutes = minutes % 60;
    return restMinutes === 0 ? `${hours} h` : `${hours} h ${String(restMinutes).padStart(2, "0")}`;
  }
  const rest = seconds % 60;
  return rest === 0 ? `${minutes} min` : `${minutes} min ${rest}`;
}

/**
 * The title of the mode for the screen. `countdownS` and `startupS` are the seconds left now (`remainingSeconds`),
 * not the ones of the state: the title counts down between two messages.
 */
export function modeTitle(state: StateOut, countdownS: number | null, startupS: number | null): string {
  switch (state.mode) {
    case Mode.STARTING:
      // At 0 the time is over but the next message is not there yet: no time is shown rather than « 0 s ».
      return startupS === null || startupS <= 0 ? "Démarrage…" : `Démarrage… encore ${formatDuration(startupS)}`;
    case Mode.SETUP:
      return "Mise en place";
    case Mode.COUNTDOWN:
      return countdownS === null || countdownS <= 0 ? "Sieste" : `Sieste dans ${formatDuration(countdownS)}`;
    case Mode.SIESTE:
      return "Sieste";
    case Mode.SILENT:
      return "Surveillance silencieuse";
    case Mode.MAINTENANCE:
      return "Maintenance";
    default: {
      // A mode added to the API breaks the build here, on `never`.
      const unknownMode: never = state.mode;
      return unknownMode;
    }
  }
}

/** Whether a phone receives the alerts and can get them (its subscription is valid): a launch needs one. */
export function hasValidRecipient(state: StateOut): boolean {
  return state.recipients.some((phone) => phone.receives_alerts && phone.subscription_valid);
}

/**
 * Whether the phone `phoneId` is the only one that can be reached with the alerts while the babyphone is in service: the
 * babyphone refuses to let it stop (`last_recipient`), so the app does not offer it.
 *
 * It mirrors the rule of the back (`require_a_recipient_left` in `backend/marmotte/phones/utils/recipients.py`): a phone
 * can be reached when it receives the alerts and its subscription is valid. One that cannot may always stop.
 */
export function isLastRecipientInService(state: StateOut, phoneId: number): boolean {
  if (!isInService(state)) {
    return false;
  }
  const reachable = state.recipients.filter((phone) => phone.receives_alerts && phone.subscription_valid);
  return reachable.length === 1 && reachable[0]?.id === phoneId;
}
