import { type FormEvent, useState } from "react";

import { isWifiPassword } from "../../network/password.ts";
import styles from "./Network.module.css";
import { PasswordField } from "./PasswordField.tsx";

type PasswordFormProps = {
  /** Name of the network, which names the form. */
  ssid: string;
  busy: boolean;
  saveOnly: boolean;
  onSubmit: (password: string) => void;
  onCancel: () => void;
};

/** The password of a protected network. It lives in this form only, and leaves it once sent. */
export function PasswordForm({ ssid, busy, saveOnly, onSubmit, onCancel }: PasswordFormProps) {
  const [password, setPassword] = useState("");
  const [shown, setShown] = useState(false);
  const ready = !busy && isWifiPassword(password);
  const send = (event: FormEvent) => {
    event.preventDefault();
    if (ready) {
      onSubmit(password);
      setPassword("");
      setShown(false);
    }
  };
  return (
    <form className={styles.form} aria-label={ssid} onSubmit={send}>
      <PasswordField value={password} onChange={setPassword} shown={shown} onShown={setShown} autoFocus />
      <div className={styles.actions}>
        <button type="button" className={styles.secondary} onClick={onCancel}>
          Annuler
        </button>
        <button type="submit" className={styles.primary} disabled={!ready}>
          {saveOnly ? "Enregistrer" : "Rejoindre"}
        </button>
      </div>
    </form>
  );
}
