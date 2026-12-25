import { type FormEvent, useId, useState } from "react";

import { getState, type NestOut, postPhoneRemoval, type StateOut } from "../../api/generated";
import { isLongEnough, pairingRequest } from "../../state/enterNest.ts";
import { removalBlock } from "../../state/recipients.ts";
import dialogStyles from "../ConfirmDialog.module.css";
import { SecretField } from "../pairing/fields.tsx";
import { TooManyTries } from "../TooManyTries.tsx";
import styles from "./Nest.module.css";
import { NestDialog } from "./NestDialog.tsx";
import { BLOCK_REASONS } from "./removalReasons.ts";
import { useSending } from "./useSending.ts";

type RemoveDialogProps = {
  nest: NestOut;
  /** The device to remove. */
  deviceId: number;
  /** The state of the babyphone now: what may be removed changes with it. */
  state: StateOut;
  /** `null` when nothing was removed here; `lastOfPerson`: the removal left that person without a device. */
  onClose: (removed: { lastOfPerson: boolean } | null) => void;
};

/**
 * The confirmation of a removal, with the security code when a member removes the device of another person. Removing this
 * device reads the state at once: the refusal of its key leads to the screen of the removal (`followPairing`).
 */
export function RemoveDialog({ nest, deviceId, state, onClose }: RemoveDialogProps) {
  const titleId = useId();
  const reasonId = useId();
  const [code, setCode] = useState("");
  const { busy, problem, waiting, wait, run } = useSending();
  /** This device was removed, and the read that unpairs it is not over. */
  const [leaving, setLeaving] = useState(false);
  const locked = busy || leaving;
  const device = state.recipients.find((other) => other.id === deviceId);
  // The name stays in the title once the device has left the state.
  const [name] = useState(() => device?.name ?? "");
  const self = deviceId === nest.phone_id;
  const needsCode = device !== undefined && device.person_id !== nest.person_id && !nest.is_admin;
  const block = device === undefined ? null : removalBlock(state, device, nest);
  const complete = device !== undefined && block === null && (!needsCode || isLongEnough(code));

  const remove = async (event: FormEvent): Promise<void> => {
    event.preventDefault();
    if (!complete) {
      return;
    }
    const lastOfPerson = state.recipients.filter((other) => other.person_id === device.person_id).length === 1;
    const sent = await run({
      send: () =>
        postPhoneRemoval({
          path: { phone_id: deviceId },
          body: needsCode ? { security_code: code } : {},
          ...pairingRequest(),
        }),
      check: async () => {
        const { data } = await getState({ throwOnError: true });
        if (data.recipients.some((other) => other.id === deviceId)) {
          throw new Error("The device is still in the nest.");
        }
      },
      unconfirmed:
        "Le babyphone n'a pas répondu. L'appareil a peut-être été retiré quand même : vérifie la liste avant de réessayer.",
    });
    if (sent?.kind === "done") {
      if (self) {
        setLeaving(true);
        // Its key is refused from now on: this read unpairs at once, rather than at the next message of the stream.
        await getState().catch(() => undefined);
      }
      onClose({ lastOfPerson });
    }
  };

  const gone = device === undefined && !locked;
  return (
    <NestDialog labelledBy={titleId} onClose={() => onClose(null)} locked={locked}>
      <h2 id={titleId} className={dialogStyles.title}>{`Retirer « ${name} » ?`}</h2>
      {gone ? (
        <>
          <p role="status">Cet appareil n'est déjà plus dans le nid.</p>
          <div className={dialogStyles.actions}>
            <button type="button" className={dialogStyles.confirm} onClick={() => onClose(null)}>
              Fermer
            </button>
          </div>
        </>
      ) : (
        <form onSubmit={(event) => void remove(event)}>
          <p className={dialogStyles.message}>
            {self
              ? "C'est cet appareil : il sort du nid et ne recevra plus rien. Pour revenir, il lui faudra une nouvelle invitation."
              : "Il ne verra plus le babyphone et ne recevra plus les alertes."}
          </p>
          {needsCode && <SecretField label="Code de sécurité" value={code} onChange={setCode} />}
          {block !== null && (
            <p id={reasonId} className={styles.reason}>
              {BLOCK_REASONS[block]}
            </p>
          )}
          {problem !== null && (
            <p role="alert" className={styles.reason}>
              {problem}
            </p>
          )}
          {waiting && <TooManyTries seconds={wait} className={styles.reason} />}
          {locked && <p role="status">Envoi au babyphone… cela peut prendre une minute.</p>}
          <div className={dialogStyles.actions}>
            {/* First, and not a submit button: the safe answer, the one the window focuses. */}
            <button type="button" className={dialogStyles.cancel} disabled={locked} onClick={() => onClose(null)}>
              Annuler
            </button>
            <button
              type="submit"
              className={dialogStyles.confirm}
              disabled={!complete || locked || waiting}
              aria-describedby={block === null ? undefined : reasonId}
            >
              Retirer
            </button>
          </div>
        </form>
      )}
    </NestDialog>
  );
}
