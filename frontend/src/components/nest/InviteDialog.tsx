import { type FormEvent, useId, useState } from "react";

import {
  type InvitationIn,
  type InvitationOut,
  type NestOut,
  type PhoneOut,
  postInvitation,
} from "../../api/generated";
import { cleanDeviceName } from "../../device/identity.ts";
import { codeText, isVoid, joinedDevice, type Target } from "../../state/invitation.ts";
import dialogStyles from "../ConfirmDialog.module.css";
import { NameField } from "../pairing/fields.tsx";
import { StepTitle } from "../StepTitle.tsx";
import { useCountdown } from "../useCountdown.ts";
import { waitText } from "../waitText.ts";
import { InviteShare } from "./InviteShare.tsx";
import styles from "./Nest.module.css";
import { NestDialog } from "./NestDialog.tsx";
import { QrCode } from "./QrCode.tsx";
import { useSending } from "./useSending.ts";

/** The choice « Une autre personne » among the people. */
const NEW_PERSON = "new";

/** The invitation on the screen: what was asked, what came back, and who it may let in. */
type Shown = { body: InvitationIn; invitation: InvitationOut; target: Target };

function Choice(props: { label: string; group: string; checked: boolean; onChoose: () => void }) {
  return (
    <label className={styles.choice}>
      <input type="radio" name={props.group} checked={props.checked} onChange={props.onChoose} />
      {props.label}
    </label>
  );
}

type InviteDialogProps = {
  nest: NestOut;
  /** The devices of the state now. */
  devices: PhoneOut[];
  onClose: () => void;
};

/**
 * The invitation of a new device: for whom, then the QR code of the address of the app and the invitation code with its
 * time left, until the device joins.
 */
export function InviteDialog({ nest, devices, onClose }: InviteDialogProps) {
  const titleId = useId();
  const personGroup = useId();
  const deviceGroup = useId();
  const [person, setPerson] = useState<number | typeof NEW_PERSON | null>(null);
  const [name, setName] = useState("");
  /** `null` while the parent did not say: one more device, or the one it replaces. */
  const [replaces, setReplaces] = useState<number | "more" | null>(null);
  const [suggested, setSuggested] = useState<string | null>(null);
  const [shown, setShown] = useState<Shown | null>(null);
  const [joined, setJoined] = useState<string | null>(null);
  const [left, startLife] = useCountdown();
  const { busy, problem, setProblem, run } = useSending();

  // Only the super admin adds a device of their own.
  const people = nest.people.filter((other) => nest.is_admin || !other.is_admin);
  const theirs = devices.filter((device) => device.person_id === person);
  const replaced = theirs.find((device) => device.id === replaces);
  let body: InvitationIn | null = null;
  if (person === NEW_PERSON) {
    const clean = cleanDeviceName(name);
    body = clean === "" ? null : { person_name: clean };
  } else if (people.some((other) => other.id === person)) {
    if (replaced !== undefined) {
      body = { person_id: person, replaces_id: replaced.id };
    } else if (replaces === "more" || theirs.length === 0) {
      body = { person_id: person };
    }
  }

  /** What was said about the last try is over: the parent chooses again. */
  const forget = (): void => {
    setSuggested(null);
    setProblem(null);
  };

  if (shown !== null && joined === null) {
    const newcomer = joinedDevice(shown.target, devices);
    if (newcomer !== undefined) {
      // Latched: whatever the state does next, this device has joined.
      setJoined(newcomer.name);
    } else if (isVoid(shown.target, devices)) {
      // A new device would be refused, and would use up its tries.
      setShown(null);
      setPerson(null);
      setReplaces(null);
      setProblem(
        "Cette invitation n'est plus valable : l'appareil à remplacer ou la personne invitée n'est plus dans le nid.",
      );
    }
  }

  const invite = async (asked: InvitationIn): Promise<void> => {
    const target: Target = {
      personId: asked.person_id ?? null,
      replacesId: asked.replaces_id ?? null,
      deviceIds: devices.map((device) => device.id),
      personIds: devices.map((device) => device.person_id),
    };
    setSuggested(null);
    const sent = await run({
      send: async () => (await postInvitation({ body: asked, throwOnError: true })).data,
      // Nothing to read: an invitation whose code was never seen is replaced by the next one.
      check: () => Promise.reject(new Error("Unknown.")),
      unconfirmed: "Le babyphone ne répond pas.",
      refused: (refusal) =>
        refusal.code === "nest_full" && refusal.phoneName !== null
          ? `Le nid a déjà 6 appareils. ${refusal.phoneName} n'a pas ouvert Marmotte depuis le plus longtemps : retire-le pour faire de la place.`
          : null,
    });
    if (sent?.kind === "done" && sent.data !== null) {
      startLife(sent.data.expires_in_s);
      setShown({ body: asked, invitation: sent.data, target });
    } else if (sent?.kind === "refused") {
      // Back to the choice: it may not be possible any more.
      setShown(null);
      setSuggested(sent.refusal.suggestedName);
    }
  };

  const submit = (event: FormEvent): void => {
    event.preventDefault();
    if (body !== null) {
      void invite(body);
    }
  };

  const close = (
    <button type="button" className={dialogStyles.cancel} disabled={busy} onClick={onClose}>
      Fermer
    </button>
  );
  const failure = problem !== null && (
    <p role="alert" className={styles.reason}>
      {problem}
    </p>
  );

  return (
    <NestDialog labelledBy={titleId} onClose={onClose} locked={busy}>
      <div id={titleId}>
        {joined !== null ? (
          <StepTitle key="joined">{`${joined} a rejoint le nid`}</StepTitle>
        ) : (
          <StepTitle key={shown === null ? "choice" : "code"}>Ajouter un appareil</StepTitle>
        )}
      </div>
      {joined !== null ? (
        <div className={dialogStyles.actions}>{close}</div>
      ) : shown !== null && left > 0 ? (
        <>
          <p>Sur le nouvel appareil, scanne ce QR code, installe Marmotte, puis saisis ce code d'invitation.</p>
          <QrCode text={shown.invitation.app_url} label="QR code de l'adresse de Marmotte" />
          <p className={styles.address}>{shown.invitation.app_url}</p>
          <p className={styles.code}>{codeText(shown.invitation.code)}</p>
          {/* Not a live region: a screen reader must not read each second. */}
          <p className={styles.time}>{`Valable encore ${waitText(left)}`}</p>
          <p>Donne ce code de vive voix ou fais-le recopier : il n'est pas dans le partage.</p>
          <InviteShare url={shown.invitation.app_url} />
          <div className={dialogStyles.actions}>{close}</div>
        </>
      ) : shown !== null ? (
        <>
          <p role="alert">Ce code a expiré</p>
          {failure}
          <div className={dialogStyles.actions}>
            {close}
            <button
              type="button"
              className={dialogStyles.confirm}
              disabled={busy}
              onClick={() => void invite(shown.body)}
            >
              Nouveau code
            </button>
          </div>
        </>
      ) : (
        <form onSubmit={submit}>
          <fieldset className={styles.choices}>
            <legend>Pour qui ?</legend>
            {people.map((other) => (
              <Choice
                key={other.id}
                group={personGroup}
                label={other.name}
                checked={person === other.id}
                onChoose={() => {
                  setPerson(other.id);
                  setReplaces(null);
                  forget();
                }}
              />
            ))}
            <Choice
              group={personGroup}
              label="Une autre personne"
              checked={person === NEW_PERSON}
              onChoose={() => {
                setPerson(NEW_PERSON);
                forget();
              }}
            />
          </fieldset>
          {person === NEW_PERSON && (
            <NameField
              label="Prénom ou surnom"
              value={name}
              onChange={(typed) => {
                setName(typed);
                forget();
              }}
            />
          )}
          {theirs.length > 0 && (
            <fieldset className={styles.choices}>
              <legend>Cet appareil…</legend>
              <Choice
                group={deviceGroup}
                label="C'est un appareil en plus"
                checked={replaces === "more"}
                onChoose={() => setReplaces("more")}
              />
              {theirs.map((device) => (
                <Choice
                  key={device.id}
                  group={deviceGroup}
                  label={`Il remplace « ${device.name} »${device.id === nest.phone_id ? " (cet appareil)" : ""}`}
                  checked={replaces === device.id}
                  onChoose={() => setReplaces(device.id)}
                />
              ))}
            </fieldset>
          )}
          {failure}
          {suggested !== null && (
            <button
              type="button"
              className={dialogStyles.cancel}
              onClick={() => {
                setName(suggested);
                forget();
              }}
            >
              {`Utiliser « ${suggested} »`}
            </button>
          )}
          <div className={dialogStyles.actions}>
            {close}
            <button type="submit" className={dialogStyles.confirm} disabled={body === null || busy}>
              Afficher le code
            </button>
          </div>
        </form>
      )}
    </NestDialog>
  );
}
