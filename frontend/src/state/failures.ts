import { ComponentStatus, FailureNotice, MicStatus, Mode, type StateOut } from "../api/generated";
import { hasValidRecipient } from "./babyphone.ts";

/** One warning of a failure, for the screens (provisional texts: lot 12). */
export type FailureWarning = { id: "mic" | "detection" | "internet" | "sending"; title: string; detail: string };

/** A micro is out of order when it hears nothing (`silent`) or when the noise test failed; `unknown` is no failure. */
export function isMicFailed(status: MicStatus): boolean {
  return status === MicStatus.SILENT || status === MicStatus.TEST_FAILED;
}

/** Failed for good: the status says it at once, the warning after a failure that lasts. */
function isMicDown({ status, warning }: StateOut["mic"]): boolean {
  return isMicFailed(status) || warning === FailureNotice.FAILED;
}

/**
 * Whether no cry alert can reach the parents now, whatever is announced yet. The sending alone does not cut them (the
 * detection sends them itself), nor a part that only stops often. On its own Wi-Fi (`setup`) the babyphone has no way
 * out, and with no valid recipient nobody is there to reach.
 */
export function alertsCut(state: StateOut): boolean {
  return (
    state.detection.status === ComponentStatus.FAILED ||
    state.detection.warning === FailureNotice.FAILED ||
    isMicDown(state.mic) ||
    state.network.internet_lost ||
    state.network.link === "setup" ||
    !hasValidRecipient(state)
  );
}

/** Whether a screen may say that the alerts go on: the detection alerts in the Sieste only, and nothing cuts them. */
export function alertsGoOn(state: StateOut): boolean {
  return state.mode === Mode.SIESTE && !alertsCut(state);
}

const CANNOT_LEAVE = "Les alertes ne peuvent pas partir";
const MISSED = "Des pleurs peuvent être manqués";

/** What is failing, the gravest first, one warning at most for each part. */
export function failureWarnings(state: StateOut): FailureWarning[] {
  const micDown = isMicDown(state.mic);
  const warnings: (FailureWarning | false)[] = [
    micDown && { id: "mic", title: CANNOT_LEAVE, detail: "Le micro est en panne." },
    state.detection.warning === FailureNotice.FAILED && {
      id: "detection",
      title: CANNOT_LEAVE,
      detail: "La détection est en panne.",
    },
    state.network.internet_lost && {
      id: "internet",
      title: "Aucune alerte ne peut partir",
      detail: "Le babyphone n'a pas internet.",
    },
    !micDown &&
      state.mic.warning === FailureNotice.UNSTABLE && {
        id: "mic",
        title: MISSED,
        detail: "Le micro s'arrête souvent.",
      },
    state.detection.warning === FailureNotice.UNSTABLE && {
      id: "detection",
      title: MISSED,
      detail: "La détection s'arrête souvent.",
    },
    state.sending.warning !== FailureNotice.NONE && {
      id: "sending",
      title:
        state.sending.warning === FailureNotice.UNSTABLE
          ? "Envoi des notifications instable"
          : "Envoi des notifications en panne",
      detail: alertsCut(state)
        ? "Les alertes ne partent plus."
        : "Pendant une Sieste, les alertes de pleur passent par le service de secours.",
    },
  ];
  return warnings.filter((warning) => warning !== false);
}
