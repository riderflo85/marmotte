import { useMutation, useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { useId } from "react";

import { failureText } from "../api/failureText.ts";
import type { PhoneOut } from "../api/generated";
import {
  getNestOptions,
  patchPhoneMutation,
  takePhoneAlertsMutation,
} from "../api/generated/@tanstack/react-query.gen";
import { useBabyphoneSilent } from "../connection/hooks.ts";
import { isLastRecipientInService } from "../state/babyphone.ts";
import { useBabyphoneState, useStreamSnapshot } from "../state/hooks.ts";
import { type BatchResult, turnAlertsOn } from "../state/recipients.ts";
import { isOldState } from "../state/stateStream.ts";
import styles from "./PhonesScreen.module.css";
import { Switch } from "./Switch.tsx";
import { useNotificationsEnabled } from "./useDeviceNotifications.ts";
import { usePushEnv } from "./usePushEnv.ts";

/** Why the last recipient of the alerts cannot stop, while the babyphone is in service (F-32). */
const LAST_RECIPIENT_REASON =
  "Dernier appareil qui reçoit les alertes : il les garde tant que le babyphone est en service";

/** What a device that cannot receive the alerts any more has to do to get them back (F-37), said on the line of another device. */
const INVALID_SUBSCRIPTION_HINT = "Ouvre Marmotte sur cet appareil pour les réactiver";

/** Why « Je prends les alertes » is greyed while the babyphone has not said which device this is. */
const TAKE_REASON_UNKNOWN = "Le babyphone n'a pas encore dit quel est cet appareil.";

/** Why it is greyed on a device whose notifications are not on. */
const TAKE_REASON_OFF = "Active les notifications de cet appareil pour recevoir les alertes";

/** Why it is greyed on a device whose own subscription the push service ended. */
const TAKE_REASON_INVALID = "Les notifications de cet appareil ne marchent plus : réactive-les dans les Réglages.";

/** What the parent reads when the change of a switch failed for a reason the app has no text for (provisional texts: lot 12). */
const TOGGLE_FAILURE_TEXT = "Le changement n'a pas été pris en compte. Réessaie.";

/** What the parent reads when taking the alerts failed for a reason the app has no text for. */
const TAKE_FAILURE_TEXT = "Cet appareil n'a pas pu prendre les alertes. Réessaie.";

/** What the parent reads when « Tous les appareils » failed for a reason the app has no text for. */
const ALL_FAILURE_TEXT = "Les appareils n'ont pas pu être changés. Réessaie.";

/** What the parent reads when some devices were changed and others were not: how many, and why the others were not. */
function partialFailureText({ total, failures }: BatchResult): string {
  const done = total - failures.length;
  const changed =
    done === 1 ? `1 appareil sur ${total} a été changé` : `${done} appareils sur ${total} ont été changés`;
  const reason = failureText(failures[0], "Le babyphone n'a pas répondu comme prévu.");
  return `${changed}. Les autres n'ont pas pu l'être. ${reason}`;
}

type PhoneRowProps = {
  phone: PhoneOut;
  /** Whether this is the device the screen runs on. */
  thisDevice: boolean;
  /** Whether it is the only device that receives the alerts while the babyphone is in service: it cannot stop. */
  lastInService: boolean;
  /** Something is being sent to the babyphone: no switch is offered meanwhile. */
  busy: boolean;
  /** What the parent reads when the last change of this device failed, or `null`. */
  failure: string | null;
  /** The parent flips the switch: `receives` is the position it asks for. */
  onToggle: (receives: boolean) => void;
};

/**
 * One device of the list: its name (« cet appareil » for the one that runs the screen), the badge of an invalid
 * subscription, and the switch « Reçoit les alertes ». The switch shows what the babyphone says (the state of the stream):
 * a change is shown when the stream brings it. The last recipient in service is greyed, with its reason.
 */
function PhoneRow({ phone, thisDevice, lastInService, busy, failure, onToggle }: PhoneRowProps) {
  const nameId = useId();
  const labelId = useId();
  const reasonId = useId();
  return (
    <li className={styles.phone}>
      <p className={styles.head}>
        <span id={nameId} className={styles.name}>
          {phone.name}
        </span>
        {thisDevice && <span className={styles.mark}>(cet appareil)</span>}
        {!phone.subscription_valid && <span className={styles.badge}>Ne reçoit plus les alertes</span>}
      </p>
      {!phone.subscription_valid && (
        <p className={styles.hint}>
          {thisDevice ? (
            <>
              {/* On this device the way back is here: the settings switch the notifications on again. */}
              {/* https://tanstack.com/router/latest/docs/framework/react/api/router/linkComponent */}
              <Link to="/settings">Réactive les notifications dans les Réglages</Link>
            </>
          ) : (
            INVALID_SUBSCRIPTION_HINT
          )}
        </p>
      )}
      <label className={styles.receives}>
        <span id={labelId}>Reçoit les alertes</span>
        {/* Named by its label and the device, so that the switches of the list can be told apart by a screen reader. */}
        <Switch
          checked={phone.receives_alerts}
          disabled={busy || lastInService}
          aria-labelledby={`${labelId} ${nameId}`}
          aria-describedby={lastInService ? reasonId : undefined}
          onChange={onToggle}
        />
      </label>
      {lastInService && (
        <p id={reasonId} className={styles.reason}>
          {LAST_RECIPIENT_REASON}
        </p>
      )}
      {failure !== null && (
        <p role="alert" className={styles.error}>
          {failure}
        </p>
      )}
    </li>
  );
}

/**
 * The phones screen: the devices that the babyphone knows (the list of the state), who receives the alerts, and how the
 * parent changes it:
 * - the switch of each device (`PATCH /api/phones/{id}`), greyed for the last recipient while the babyphone is in
 *   service (the same rule as the back's, `isLastRecipientInService`, and the refusal `last_recipient` has its text too);
 * - « Je prends les alertes » (F-33): this device becomes the only recipient, which needs a subscription that
 *   works on this device;
 * - « Tous les appareils »: every device whose subscription is valid receives the alerts (one request per device).
 *
 * No answer is written into the cache of the state (the alarm reads there the state of the last contact): a change shows
 * when the stream brings it.
 */
export function PhonesScreen() {
  const { state } = useBabyphoneState();
  const unreachable = useBabyphoneSilent();
  const stream = useStreamSnapshot();
  // Which device this is comes from the nest, read again when the devices of the state change (`StateStream`).
  // https://tanstack.com/query/latest/docs/framework/react/reference/useQuery
  const phoneId = useQuery(getNestOptions()).data?.phone_id ?? null;
  const enabled = useNotificationsEnabled(usePushEnv());

  // Each action is a mutation: its state (pending, failure) is what the screen reads.
  // https://tanstack.com/query/latest/docs/framework/react/reference/useMutation
  // https://tanstack.com/query/latest/docs/framework/react/guides/mutations
  const toggle = useMutation(patchPhoneMutation());
  const take = useMutation(takePhoneAlertsMutation());
  const enableAll = useMutation({ mutationFn: turnAlertsOn });
  const busy = toggle.isPending || take.isPending || enableAll.isPending;
  const chooseId = useId();
  const takeReasonId = useId();
  const allReasonId = useId();

  if (state === undefined) {
    return (
      <div className={styles.phones}>
        <h1>Téléphones</h1>
        <p role="status" className={styles.unknown}>
          {unreachable ? "La liste des appareils n'est pas connue." : "Connexion au babyphone…"}
        </p>
      </div>
    );
  }

  // A new action starts clean: the failure of the previous one is over.
  const changeRecipient = (phone: PhoneOut, receives: boolean): void => {
    take.reset();
    enableAll.reset();
    toggle.mutate({ path: { phone_id: phone.id }, body: { receives_alerts: receives } });
  };
  // « Je prends les alertes » needs a subscription that works on this device.
  const thisPhone = state.recipients.find((phone) => phone.id === phoneId);
  let takeReason: string | null = null;
  if (thisPhone === undefined) {
    takeReason = TAKE_REASON_UNKNOWN;
  } else if (!thisPhone.subscription_valid) {
    takeReason = enabled ? TAKE_REASON_INVALID : TAKE_REASON_OFF;
  }
  const takeAlerts = (): void => {
    if (takeReason === null) {
      toggle.reset();
      enableAll.reset();
      // The babyphone knows which device asks: no identifier to give.
      take.mutate({});
    }
  };

  // The devices that « Tous les appareils » changes: a valid subscription that does not receive the alerts yet.
  const targets = state.recipients.filter((phone) => phone.subscription_valid && !phone.receives_alerts);
  const turnAllOn = (): void => {
    toggle.reset();
    take.reset();
    enableAll.mutate(targets.map((phone) => phone.id));
  };
  let allReason: string | null = null;
  if (targets.length === 0) {
    if (!state.recipients.some((phone) => phone.subscription_valid)) {
      allReason = "Aucun appareil ne peut recevoir les alertes.";
    } else if (state.recipients.some((phone) => !phone.subscription_valid)) {
      allReason = "Tous les appareils qui le peuvent reçoivent déjà les alertes.";
    } else {
      allReason = "Tous les appareils reçoivent déjà les alertes.";
    }
  }

  const toggledId = toggle.variables?.path.phone_id;
  // Silent, or waiting again for a message after the app came back to the front: the list is the last one known.
  const stale = isOldState(stream);

  return (
    <div className={styles.phones}>
      <h1>Téléphones</h1>
      {state.recipients.length === 0 ? (
        <p className={styles.empty}>Aucun appareil n'est enregistré sur le babyphone.</p>
      ) : (
        // The list is greyed (still readable) when the babyphone no longer answers: it is the last one the app knows.
        // `role="list"`: Safari no longer announces a list whose bullets are hidden (`list-style: none`).
        <ul className={styles.list} role="list" aria-label="Appareils du babyphone" data-stale={stale}>
          {state.recipients.map((phone) => (
            <PhoneRow
              key={phone.id}
              phone={phone}
              thisDevice={phone.id === phoneId}
              lastInService={isLastRecipientInService(state, phone.id)}
              busy={busy}
              failure={toggle.isError && toggledId === phone.id ? failureText(toggle.error, TOGGLE_FAILURE_TEXT) : null}
              onToggle={(receives) => changeRecipient(phone, receives)}
            />
          ))}
        </ul>
      )}

      <section className={styles.choose} aria-labelledby={chooseId}>
        <h2 id={chooseId}>Choisir qui reçoit les alertes</h2>
        <p className={styles.explanation}>
          « Je prends les alertes » : cet appareil devient le seul à les recevoir. « Tous les appareils » : chaque
          appareil dont les notifications marchent les reçoit.
        </p>
        <div className={styles.action}>
          <button
            type="button"
            className={styles.primary}
            disabled={takeReason !== null || busy}
            aria-describedby={takeReason === null ? undefined : takeReasonId}
            onClick={takeAlerts}
          >
            Je prends les alertes
          </button>
          {takeReason !== null && (
            <p id={takeReasonId} className={styles.reason}>
              {takeReason}{" "}
              {/* The notifications are switched on in the settings: they do nothing for a device not known yet. */}
              {/* https://tanstack.com/router/latest/docs/framework/react/api/router/linkComponent */}
              {takeReason !== TAKE_REASON_UNKNOWN && <Link to="/settings">Aller aux réglages</Link>}
            </p>
          )}
        </div>
        <div className={styles.action}>
          <button
            type="button"
            className={styles.secondary}
            disabled={allReason !== null || busy}
            aria-describedby={allReason === null ? undefined : allReasonId}
            onClick={turnAllOn}
          >
            Tous les appareils
          </button>
          {allReason !== null && (
            <p id={allReasonId} className={styles.reason}>
              {allReason}
            </p>
          )}
        </div>
        {take.isError && (
          <p role="alert" className={styles.error}>
            {failureText(take.error, TAKE_FAILURE_TEXT)}
          </p>
        )}
        {enableAll.isError && (
          <p role="alert" className={styles.error}>
            {failureText(enableAll.error, ALL_FAILURE_TEXT)}
          </p>
        )}
        {enableAll.isSuccess && enableAll.data.failures.length > 0 && (
          <p role="alert" className={styles.error}>
            {partialFailureText(enableAll.data)}
          </p>
        )}
      </section>
    </div>
  );
}
