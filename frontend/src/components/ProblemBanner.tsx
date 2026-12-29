import {
  diagnose,
  durableCutMessage,
  isDurableCut,
  isLiveProblem,
  type LiveTrouble,
  problemMessage,
  steadyNow,
} from "../connection/diagnosis.ts";
import { useBabyphoneSilent, useOnline } from "../connection/hooks.ts";
import { alertsGoOn } from "../state/failures.ts";
import { useBabyphoneState, useNow, useStreamSnapshot } from "../state/hooks.ts";
import { isOldState } from "../state/stateStream.ts";
import styles from "./ProblemBanner.module.css";

type ProblemBannerProps = {
  /** What is wrong with the live (`LiveSnapshot.trouble`): it does not come (`broken`), or the image stopped. */
  liveTrouble: LiveTrouble;
  /** When the trouble of the live began (`LiveSnapshot.troubleSince`, on `steadyNow`), or `null`. */
  troubleSince: number | null;
};

/**
 * Says why the live is cut, one cause only: this device without a network, the babyphone that does not answer, or the
 * live that does not come (`diagnose`). Nothing when nothing is wrong.
 *
 * A live that does not come for 2 min, with the babyphone answering and the device on the network, gets the strong
 * warning instead: "Le live ne revient pas. Les alertes continuent." It makes no sound: the alarm of the app is for a
 * babyphone that says nothing. The two other causes keep their own message however long they last.
 *
 * "Les alertes continuent." is said only when they do (`alertsGoOn`), on a state that is not an old one.
 */
export function ProblemBanner({ liveTrouble, troubleSince }: ProblemBannerProps) {
  const online = useOnline();
  const babyphoneSilent = useBabyphoneSilent();
  const now = useNow(1000, steadyNow);
  const { state } = useBabyphoneState();
  const oldState = isOldState(useStreamSnapshot());
  const problem = diagnose({ online, babyphoneSilent, liveTrouble });
  if (problem === null) {
    return null;
  }
  const durable = isLiveProblem(problem) && isDurableCut(troubleSince, now);
  const goOn = state !== undefined && !oldState && alertsGoOn(state);
  const message = durable ? durableCutMessage(goOn) : problemMessage(problem, goOn);
  return (
    // A change that matters, said to a screen reader as it comes: `alert` for the strong warning, `status` otherwise.
    // https://developer.mozilla.org/en-US/docs/Web/Accessibility/ARIA/Reference/Roles/alert_role
    // https://developer.mozilla.org/en-US/docs/Web/Accessibility/ARIA/Reference/Roles/status_role
    <div className={durable ? `${styles.banner} ${styles.strong}` : styles.banner} role={durable ? "alert" : "status"}>
      <p className={styles.title}>{message.title}</p>
      {message.detail !== "" && <p className={styles.detail}>{message.detail}</p>}
    </div>
  );
}
