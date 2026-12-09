import { useMutation, useQuery } from "@tanstack/react-query";
import { useState } from "react";

import { ApiRefusal, isUnreachable } from "../api/client.ts";
import { getVapidKeyOptions, queueTestNotificationMutation } from "../api/generated/@tanstack/react-query.gen";
import { refusalText } from "../api/refusals.ts";
import {
  type EnableResult,
  enableNotifications,
  notificationsEnabled,
  type PushEnv,
  pushSupport,
} from "../device/notifications.ts";
import { detectCurrentPlatform, type Platform } from "../device/platform.ts";
import styles from "./NotificationsPanel.module.css";
import { usePushEnv } from "./usePushEnv.ts";

/** Why a switch on of the notifications failed (provisional texts: lot 12). */
type FailureReason = Extract<EnableResult, { ok: false }>["reason"];

/** What the parent reads for each way the switch on can fail. */
const FAILURE_TEXT: Record<FailureReason, string> = {
  denied:
    "Les notifications ne sont pas autorisées pour Marmotte. Autorise-les dans les réglages du navigateur (ou de l'appareil), puis recommence.",
  unsupported:
    "Ce navigateur ne sait pas s'abonner aux notifications. Essaie avec Chrome, Firefox ou Safari, et vérifie que l'adresse de l'app commence par https.",
  "refused-by-babyphone":
    "Ce navigateur ne peut pas recevoir les notifications de Marmotte ; utilise Chrome, Firefox ou Safari.",
  "babyphone-error": "Le babyphone n'a pas pu enregistrer cet appareil. Réessaie dans un instant.",
  unreachable: "Le babyphone ne répond pas. Vérifie le Wi-Fi, puis réessaie.",
};

/** What the parent reads on an iPhone or an iPad where the app is not installed: there, only an app on the home screen can. */
const NEEDS_INSTALL_TEXT =
  "Pour recevoir les notifications sur iPhone ou iPad, installe d'abord Marmotte sur l'écran d'accueil (Partager, puis « Sur l'écran d'accueil »), puis ouvre-la depuis son icône.";

/** What the parent reads of the result of "Envoyer un test": how many devices the babyphone sent it to. */
function sentText(recipients: number): string {
  if (recipients === 0) {
    return "Test créé, mais aucun appareil ne peut le recevoir.";
  }
  return `Test envoyé à ${recipients} ${recipients === 1 ? "appareil" : "appareils"}.`;
}

/** What the parent reads when the test did not go. */
function testFailureText(error: unknown): string {
  if (error instanceof ApiRefusal) {
    return refusalText(error.code);
  }
  if (isUnreachable(error)) {
    return "Le babyphone ne répond pas.";
  }
  return "Le test n'a pas pu être envoyé. Réessaie.";
}

type NotificationsPanelProps = {
  /** The name of this device, as the babyphone will list it. */
  name: string;
  /** The device this runs on (the one of the browser by default). A test gives its own. */
  platform?: Platform;
  /** What the notifications use of the browser (the real one by default). A test gives its own. */
  env?: PushEnv;
  /** Called once, when the notifications have just been switched on. */
  onEnabled?: () => void;
};

/**
 * The notifications of this device: whether they are on, "Activer" to switch them on, "Envoyer un test" once they are,
 * and, when they cannot be, what to do (install the app, allow them in the settings, use another browser).
 *
 * "Activer" asks the permission in the tap itself, which iOS requires (`enableNotifications`). A failure never blocks
 * the screen that shows the panel: it is said here, and the parent goes on.
 */
export function NotificationsPanel({ name, platform, env, onEnabled }: NotificationsPanelProps) {
  const pushEnv = usePushEnv(env);
  const [device] = useState<Platform>(() => platform ?? detectCurrentPlatform());
  const [asking, setAsking] = useState(false);
  const [failure, setFailure] = useState<FailureReason | null>(null);
  // "Envoyer un test" is a mutation: the generated one, whose state (pending, result, error) the panel reads.
  // https://tanstack.com/query/latest/docs/framework/react/reference/useMutation
  // https://tanstack.com/query/latest/docs/framework/react/guides/mutations
  const test = useMutation(queueTestNotificationMutation());

  const support = pushSupport(device, pushEnv);
  const enabled = notificationsEnabled(pushEnv);
  // A permission the browser holds as refused cannot be asked for again: only its settings can change it.
  const blocked = support === "supported" && !enabled && pushEnv.notification?.permission === "denied";
  const canEnable = support === "supported" && !enabled && !blocked;

  // The key of the babyphone is loaded as soon as "Activer" is offered, and watched for as long as it is: the tap then has
  // no request to wait for between the permission and the subscription, which iOS requires (the page of lot 3 did the
  // same when it opened). A query that something watches is not forgotten by the cache, whereas a one-shot `prefetchQuery`
  // is, 5 min after it ended: a panel left open longer would fall back on a request inside the tap. `staleTime: Infinity`:
  // the key is not loaded again while it is watched. `retry: false`: a babyphone that does not answer is not retried here,
  // the tap asks again. The cache is the one of the notifications (`pushEnv.queryClient`), where the tap reads the key.
  // https://tanstack.com/query/latest/docs/framework/react/reference/useQuery
  // https://tanstack.com/query/latest/docs/framework/react/guides/caching
  useQuery({ ...getVapidKeyOptions(), enabled: canEnable, staleTime: Infinity, retry: false }, pushEnv.queryClient);

  const enable = (): void => {
    setAsking(true);
    setFailure(null);
    // The permission is asked by this very call, inside the tap, before anything is awaited.
    void enableNotifications(name, pushEnv).then((result) => {
      setAsking(false);
      if (result.ok) {
        onEnabled?.();
      } else {
        setFailure(result.reason);
      }
    });
  };

  let state: string;
  if (support === "needs-install") {
    state = NEEDS_INSTALL_TEXT;
  } else if (support === "unsupported") {
    state = FAILURE_TEXT.unsupported;
  } else if (enabled) {
    state = "Les notifications sont activées sur cet appareil.";
  } else if (blocked) {
    state = FAILURE_TEXT.denied;
  } else {
    state = "Les notifications ne sont pas encore activées sur cet appareil.";
  }
  // A refusal that leaves the permission held as refused is already said by the state: it is not said twice.
  const failureText = failure === null || (blocked && failure === "denied") ? null : FAILURE_TEXT[failure];

  return (
    <div className={styles.panel}>
      <p role="status" className={styles.state}>
        {state}
      </p>
      {failureText !== null && (
        <p role="alert" className={styles.problem}>
          {failureText}
        </p>
      )}
      {canEnable && (
        <button type="button" className={styles.button} disabled={asking} onClick={enable}>
          Activer
        </button>
      )}
      {enabled && (
        <button type="button" className={styles.secondary} disabled={test.isPending} onClick={() => test.mutate({})}>
          Envoyer un test
        </button>
      )}
      {enabled && test.isSuccess && <p role="status">{sentText(test.data.recipients)}</p>}
      {enabled && test.isError && (
        <p role="alert" className={styles.problem}>
          {testFailureText(test.error)}
        </p>
      )}
    </div>
  );
}
