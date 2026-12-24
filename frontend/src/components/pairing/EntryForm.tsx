import { type FormEvent, type ReactNode, useState } from "react";

import { getState, type PairedOut } from "../../api/generated";
import { refusalText } from "../../api/refusals.ts";
import { enterNest, type Entry } from "../../state/enterNest.ts";
import { useCountdown } from "../useCountdown.ts";
import styles from "../WelcomeFlow.module.css";

/** What the three forms share. */
export type EntryFormProps = {
  /** The name of this device, kept by the caller from one form to the other. */
  deviceName: string;
  onDeviceName: (name: string) => void;
  /** The device is in the nest. `null` when the answer never came and the state said it afterwards. */
  onPaired: (paired: PairedOut | null) => void;
  /** Told while a request is being sent: the form must then stay where it is. */
  onBusy?: (busy: boolean) => void;
  /** The babyphone refused the codes: the nest may not be what it was. */
  onRefused?: () => void;
};

/** A wait in words: « 4 min 59 s ». */
function waitText(seconds: number): string {
  const minutes = Math.floor(seconds / 60);
  return minutes === 0 ? `${seconds} s` : `${minutes} min ${seconds % 60} s`;
}

/** The sentence for a refusal; `refused` is the one of this form for wrong codes. */
function problemText(entry: Exclude<Entry, { kind: "paired" }>, refused: string, unconfirmed: string): string {
  if (entry.kind === "unconfirmed") {
    return `Le babyphone n'a pas répondu et cet appareil n'est pas appairé. La demande a peut-être abouti quand même : ${unconfirmed}`;
  }
  if (entry.kind === "failed") {
    return refusalText("");
  }
  const { code, phoneName } = entry.refusal;
  if (code === "pairing_refused") {
    return refused;
  }
  if (code === "nest_full" && phoneName !== null) {
    return `Le nid a déjà 6 appareils. ${phoneName} n'a pas ouvert Marmotte depuis le plus longtemps : retire-le depuis un autre appareil.`;
  }
  return refusalText(code);
}

type FormProps = {
  /** What the button says. */
  submitLabel: string;
  /** Whether every field is filled. */
  complete: boolean;
  /** Why the form cannot be sent as it is, said at the tap without asking the babyphone. */
  invalid?: string | null;
  /** Sends the way into the nest. */
  send: () => Promise<PairedOut>;
  onPaired: (paired: PairedOut | null) => void;
  /** The sentence when the babyphone refuses the codes of this form: it does not say which one is wrong. */
  refused: string;
  /** What to do if a try that got no answer had worked all the same. */
  unconfirmed: string;
  /** Takes a refusal in charge instead of the form: `true` if it did. */
  onRefusal?: (code: string) => boolean;
  onBusy?: (busy: boolean) => void;
  onRefused?: () => void;
  /** The fields. */
  children: ReactNode;
};

/**
 * The form of a way into the nest: one request at a time (not a TanStack mutation: `followPairing` empties that cache at
 * a change of pairing, and the form would lose its result), the refusal in words, and the wait after too many tries.
 */
export function EntryForm(props: FormProps) {
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const [tooMany, setTooMany] = useState(false);
  const [wait, startWait] = useCountdown();
  const waiting = tooMany && wait > 0;

  const submit = (event: FormEvent): void => {
    // The browser must not send the form itself: the page would reload.
    // https://developer.mozilla.org/en-US/docs/Web/API/HTMLFormElement/submit_event
    event.preventDefault();
    if (busy || waiting || !props.complete) {
      return;
    }
    setTooMany(false);
    setProblem(props.invalid ?? null);
    if (props.invalid) {
      return;
    }
    setBusy(true);
    props.onBusy?.(true);
    void enterNest(props.send, () => getState({ throwOnError: true })).then((entry) => {
      setBusy(false);
      props.onBusy?.(false);
      if (entry.kind === "paired") {
        props.onPaired(entry.paired);
        return;
      }
      if (entry.kind === "refused") {
        const { code, retryAfterS } = entry.refusal;
        if (code === "pairing_refused") {
          props.onRefused?.();
        }
        if (props.onRefusal?.(code)) {
          return;
        }
        if (code === "too_many_attempts" && retryAfterS !== null) {
          setTooMany(true);
          startWait(retryAfterS);
          return;
        }
      }
      setProblem(problemText(entry, props.refused, props.unconfirmed));
    });
  };

  return (
    <form onSubmit={submit}>
      {props.children}
      {problem !== null && (
        <p role="alert" className={styles.warning}>
          {problem}
        </p>
      )}
      {waiting && (
        <>
          <p role="alert" className={styles.warning}>
            Trop d'essais.
          </p>
          {/* Outside the alert: a screen reader must not read each second. */}
          <p>{`Nouvel essai possible dans ${waitText(wait)}.`}</p>
        </>
      )}
      {busy && <p role="status">Envoi au babyphone… cela peut prendre une minute.</p>}
      <div className={styles.actions}>
        <button type="submit" className={styles.primary} disabled={busy || waiting || !props.complete}>
          {props.submitLabel}
        </button>
      </div>
    </form>
  );
}
