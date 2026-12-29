import { useMutation } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { createPortal } from "react-dom";

import { failureText } from "../api/failureText.ts";
import { Service } from "../api/generated";
import { postRebootMutation } from "../api/generated/@tanstack/react-query.gen";
import { steadyNow } from "../connection/diagnosis.ts";
import { useAlarm } from "../connection/hooks.ts";
import { useBabyphoneState, useNow, useStreamSnapshot } from "../state/hooks.ts";
import { followRestart, type RestartWatch, watchRestart } from "../state/restart.ts";
import { ConfirmDialog } from "./ConfirmDialog.tsx";
import styles from "./RebootButton.module.css";

/** How long a failed request stays written once a restart is no longer offered: long enough to be read. */
const ERROR_SHOWN_MS = 10_000;

/** What the window says: what the restart cuts, and what comes back by itself. */
function confirmMessage(service: Service | undefined): string {
  const cut = "Le live sera coupé, jusqu'à 2 min 30.";
  switch (service) {
    case Service.SIESTE:
      return `${cut} La Sieste reprendra seule.`;
    case Service.SILENT:
      return `${cut} La Surveillance reprendra seule.`;
    default:
      return cut;
  }
}

/**
 * « Redémarrer le babyphone », when the babyphone allows it and answers; then « Le babyphone redémarre… » until it is
 * back (`followRestart`), or why the request failed. It decides alone what it draws: its screen keeps it mounted, so
 * that neither text is lost when the warnings go.
 *
 * `overImage`: the look over the image of the live.
 */
export function RebootButton({ overImage = false }: { overImage?: boolean }) {
  const { state } = useBabyphoneState();
  const stream = useStreamSnapshot();
  const now = useNow(1000, steadyNow);
  const alarmRinging = useAlarm().ringing;
  const [confirming, setConfirming] = useState(false);
  const [watch, setWatch] = useState<RestartWatch | null>(null);
  // Watched from the request on: a cut that comes before the answer counts too.
  // https://tanstack.com/query/latest/docs/framework/react/reference/useMutation
  // https://tanstack.com/query/latest/docs/framework/react/guides/mutations
  const reboot = useMutation({
    ...postRebootMutation(),
    onMutate: () => setWatch(watchRestart(steadyNow(), state?.mode, stream.status)),
  });

  // State adjusted while rendering, as the docs do for what follows a change of the data.
  // https://react.dev/learn/you-might-not-need-an-effect#adjusting-some-state-when-a-prop-changes
  if (watch !== null) {
    const next = followRestart(watch, now, state?.mode, stream.status);
    if (next !== watch) {
      setWatch(next);
    }
  }
  const restarting = reboot.isSuccess && watch !== null;
  const offered = state?.reboot_allowed === true && stream.status !== "silent";
  // The window closes when the restart is no longer offered, or when the alarm rings (a modal window would make it
  // inert).
  if (confirming && (!offered || alarmRinging)) {
    setConfirming(false);
  }

  const { isError, reset } = reboot;
  // https://react.dev/reference/react/useEffect
  useEffect(() => {
    if (!isError || offered) {
      return;
    }
    const timer = setTimeout(reset, ERROR_SHOWN_MS);
    return () => clearTimeout(timer);
  }, [isError, offered, reset]);

  if (!restarting && !offered && !isError) {
    return null;
  }
  return (
    <div className={overImage ? `${styles.reboot} ${styles.overImage}` : styles.reboot}>
      {restarting && (
        <p role="status" className={styles.restarting}>
          Le babyphone redémarre…
        </p>
      )}
      {isError && (
        <p role="alert" className={styles.error}>
          {failureText(reboot.error, "Le redémarrage n'a pas pu être demandé. Réessaie.")}
        </p>
      )}
      {!restarting && offered && (
        <button type="button" className={styles.button} disabled={reboot.isPending} onClick={() => setConfirming(true)}>
          Redémarrer le babyphone
        </button>
      )}
      {/* In the body: over the live, the window would take the touches and the events of the zone of the zoom. */}
      {/* https://react.dev/reference/react-dom/createPortal */}
      {confirming &&
        createPortal(
          <ConfirmDialog
            title="Redémarrer le babyphone ?"
            message={confirmMessage(state?.service)}
            confirmLabel="Redémarrer"
            onConfirm={() => {
              setConfirming(false);
              reboot.mutate({});
            }}
            onCancel={() => setConfirming(false)}
          />,
          document.body,
        )}
    </div>
  );
}
