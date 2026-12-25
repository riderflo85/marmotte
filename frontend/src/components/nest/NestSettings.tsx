import { useQuery, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useId, useState } from "react";

import { getNest, patchNest } from "../../api/generated";
import { getNestOptions, getNestQueryKey } from "../../api/generated/@tanstack/react-query.gen";
import { cleanDeviceName } from "../../device/identity.ts";
import { isLongEnough, pairingRequest } from "../../state/enterNest.ts";
import dialogStyles from "../ConfirmDialog.module.css";
import { NameField, SecretField } from "../pairing/fields.tsx";
import { TooManyTries } from "../TooManyTries.tsx";
import styles from "./Nest.module.css";
import { useSending } from "./useSending.ts";

/** The name of the nest: saved on its own. */
function NestName({ saved, onSent }: { saved: string; onSent: () => void }) {
  // `null` while the field shows the name of the babyphone.
  const [typed, setTyped] = useState<string | null>(null);
  const [done, setDone] = useState(false);
  const { busy, problem, run } = useSending();
  const name = cleanDeviceName(typed ?? saved);

  const save = async (event: FormEvent): Promise<void> => {
    event.preventDefault();
    setDone(false);
    const sent = await run({
      send: () => patchNest({ body: { name }, throwOnError: true }),
      check: async () => {
        if ((await getNest({ throwOnError: true })).data.name !== name) {
          throw new Error("The name did not change.");
        }
      },
      unconfirmed: "Le babyphone n'a pas répondu. Le nom a peut-être changé quand même : vérifie avant de réessayer.",
    });
    onSent();
    if (sent?.kind === "done") {
      setTyped(null);
      setDone(true);
    }
  };

  return (
    <form className={styles.form} onSubmit={(event) => void save(event)}>
      <NameField
        label="Nom du nid"
        value={typed ?? saved}
        onChange={(value) => {
          setDone(false);
          setTyped(value);
        }}
      />
      {problem !== null && (
        <p role="alert" className={styles.reason}>
          {problem}
        </p>
      )}
      {done && <p role="status">Nom du nid enregistré.</p>}
      <button type="submit" className={dialogStyles.cancel} disabled={busy || name === "" || name === saved}>
        Enregistrer le nom du nid
      </button>
    </form>
  );
}

/** The change of the security code: the current one is asked, so that an unlocked phone is not enough. */
function SecurityCodeChange({ onSent }: { onSent: () => void }) {
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [again, setAgain] = useState("");
  const [done, setDone] = useState(false);
  const { busy, problem, setProblem, waiting, wait, run } = useSending();
  const complete = isLongEnough(current) && isLongEnough(next) && again !== "";

  const change = async (event: FormEvent): Promise<void> => {
    event.preventDefault();
    setDone(false);
    if (!complete) {
      return;
    }
    if (next !== again) {
      setProblem("Les deux codes de sécurité ne sont pas pareils.");
      return;
    }
    const sent = await run({
      send: () => patchNest({ body: { current_security_code: current, security_code: next }, ...pairingRequest() }),
      // The babyphone never says a code.
      check: () => Promise.reject(new Error("Unknown.")),
      unconfirmed:
        "Le babyphone n'a pas répondu. Le code a peut-être changé quand même : à la prochaine demande, essaie le nouveau.",
    });
    onSent();
    if (sent?.kind === "done") {
      setCurrent("");
      setNext("");
      setAgain("");
      setDone(true);
    }
  };

  return (
    <form className={styles.form} onSubmit={(event) => void change(event)}>
      <SecretField label="Code de sécurité actuel" value={current} onChange={setCurrent} />
      <SecretField label="Nouveau code de sécurité" value={next} onChange={setNext} />
      <SecretField label="Nouveau code, encore une fois" value={again} onChange={setAgain} />
      <p className={styles.time}>8 caractères au moins. Note-le : l'app ne le montre jamais.</p>
      {problem !== null && (
        <p role="alert" className={styles.reason}>
          {problem}
        </p>
      )}
      {waiting && <TooManyTries seconds={wait} className={styles.reason} />}
      {busy && <p role="status">Envoi au babyphone… cela peut prendre une minute.</p>}
      {done && <p role="status">Code de sécurité changé.</p>}
      <button type="submit" className={dialogStyles.cancel} disabled={!complete || busy || waiting}>
        Changer le code
      </button>
    </form>
  );
}

/** The settings of the nest, for the super admin only; nothing for a member. */
export function NestSettings() {
  const titleId = useId();
  const queryClient = useQueryClient();
  // https://tanstack.com/query/latest/docs/framework/react/reference/useQuery
  const nest = useQuery(getNestOptions()).data;
  if (nest === undefined || !nest.is_admin) {
    return null;
  }
  // The nest is not the state of the babyphone: it may be read again.
  // https://tanstack.com/query/latest/docs/framework/react/guides/query-invalidation
  const readAgain = (): void => void queryClient.invalidateQueries({ queryKey: getNestQueryKey() });
  return (
    <section className={styles.settings} aria-labelledby={titleId}>
      <h2 id={titleId}>Le nid</h2>
      <NestName saved={nest.name} onSent={readAgain} />
      <SecurityCodeChange onSent={readAgain} />
    </section>
  );
}
