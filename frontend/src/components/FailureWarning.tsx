import { alertsCut, failureWarnings } from "../state/failures.ts";
import { useBabyphoneState, useStreamSnapshot } from "../state/hooks.ts";
import { isOldState } from "../state/stateStream.ts";
import styles from "./ProblemBanner.module.css";

/**
 * The gravest failure of the babyphone, over the image of the live, in the look of `ProblemBanner`: strong when the
 * alerts are cut. Greyed when the state may be an old one, and nothing when the babyphone says nothing: `ProblemBanner`
 * says it, which matters more, and there is no room for both.
 */
export function FailureWarning() {
  const { state } = useBabyphoneState();
  const stream = useStreamSnapshot();
  if (state === undefined || stream.status === "silent") {
    return null;
  }
  const [warning] = failureWarnings(state);
  if (warning === undefined) {
    return null;
  }
  const strong = alertsCut(state);
  return (
    // https://developer.mozilla.org/en-US/docs/Web/Accessibility/ARIA/Reference/Roles/alert_role
    // https://developer.mozilla.org/en-US/docs/Web/Accessibility/ARIA/Reference/Roles/status_role
    <div
      className={strong ? `${styles.banner} ${styles.strong}` : styles.banner}
      role={strong ? "alert" : "status"}
      data-stale={isOldState(stream)}
    >
      <p className={styles.title}>{warning.title}</p>
      <p className={styles.detail}>{warning.detail}</p>
    </div>
  );
}
