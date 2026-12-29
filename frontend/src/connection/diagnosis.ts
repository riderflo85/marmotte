import { formatDuration } from "../state/babyphone.ts";

/**
 * How long a cut lasts before it counts as durable: the live that does not come back gets a strong warning, and a
 * babyphone that says nothing rings the alarm (`alarm.ts` imports it from here: the same 2 min).
 */
export const DURABLE_CUT_MS = 120_000;

/**
 * What cuts the app off from the babyphone, from the nearest cause to the farthest:
 * - `device-offline`: this device has no network;
 * - `babyphone-silent`: the babyphone does not answer (or was never reached since the app opened);
 * - `live-broken`: the babyphone answers but the live does not come;
 * - `image-frozen`: the live came, then the image stopped.
 */
export type Problem = "device-offline" | "babyphone-silent" | "live-broken" | "image-frozen";

/** Whether a cause lies in the live itself (the device and the babyphone are fine, the live is what does not come). */
export function isLiveProblem(problem: Problem): boolean {
  return problem === "live-broken" || problem === "image-frozen";
}

/** What the live shows: nothing wrong, a live that does not come, or an image that stopped. */
export type LiveTrouble = "none" | "broken" | "frozen";

/**
 * The single cause to show, the first that applies, in this order: this device, then the babyphone, then the live. A
 * device without a network cannot tell if the babyphone answers, and a babyphone that is silent explains a live that
 * is broken. `null` when nothing is wrong.
 *
 * `babyphoneSilent` is true when the stream is silent, or when the babyphone was never reached since the app opened.
 */
export function diagnose(input: {
  online: boolean;
  babyphoneSilent: boolean;
  liveTrouble: LiveTrouble;
}): Problem | null {
  if (!input.online) {
    return "device-offline";
  }
  if (input.babyphoneSilent) {
    return "babyphone-silent";
  }
  switch (input.liveTrouble) {
    case "broken":
      return "live-broken";
    case "frozen":
      return "image-frozen";
    case "none":
      return null;
  }
}

/** What a screen writes about a cut: a title, and a detail under it (empty when there is nothing to add). */
export type ProblemMessage = { title: string; detail: string };

/** What is said of the alerts when the live alone is cut; nothing unless they go on (`alertsGoOn`). */
function alertsDetail(alertsGoOn: boolean): string {
  return alertsGoOn ? "Les alertes continuent." : "";
}

/** The texts of a cause (provisional: the final texts come at lot 12). */
export function problemMessage(problem: Problem, alertsGoOn: boolean): ProblemMessage {
  switch (problem) {
    case "device-offline":
      return { title: "Cet appareil n'a plus de réseau.", detail: "Vérifie son Wi-Fi." };
    case "babyphone-silent":
      // The app cannot tell a device on another network from a babyphone that is off (F-30, F-43): it asks both.
      return { title: "Le babyphone ne répond pas.", detail: "Es-tu sur le même Wi-Fi que lui ? Est-il branché ?" };
    case "live-broken":
      return { title: "Le live est en panne sur le babyphone, nouvel essai…", detail: alertsDetail(alertsGoOn) };
    case "image-frozen":
      return { title: "Image figée, reconnexion…", detail: "" };
  }
}

/**
 * The strong warning of a live that does not come back, shown once the cut is durable (`isDurableCut`) while the stream
 * is alive: the alerts do not depend on the live. It makes no sound.
 */
export function durableCutMessage(alertsGoOn: boolean): ProblemMessage {
  return { title: "Le live ne revient pas.", detail: alertsDetail(alertsGoOn) };
}

/** The message of the alarm, which rings when the babyphone has said nothing for `DURABLE_CUT_MS` ("2 min"). */
export const ALARM_MESSAGE = `Le babyphone ne répond plus depuis ${formatDuration(DURABLE_CUT_MS / 1000)}.`;

/**
 * The clock that measures the troubles of the live (ms, from an arbitrary start): unlike `Date.now()`, it does not move
 * when the time of the device is changed. It may stand still while the device sleeps: the alarm, which must see a sleep,
 * does not use it.
 *
 * https://developer.mozilla.org/en-US/docs/Web/API/Performance/now
 */
export const steadyNow = (): number => performance.now();

/**
 * Whether a cut that began at `troubleSince` (`steadyNow`, `null` when there is no cut) has lasted `DURABLE_CUT_MS` at
 * `now` (the same clock).
 */
export function isDurableCut(troubleSince: number | null, now: number): boolean {
  return troubleSince !== null && now - troubleSince >= DURABLE_CUT_MS;
}
