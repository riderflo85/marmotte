import { type FormEvent, useId, useState } from "react";

import type { ChooseNetworkIn } from "../../api/generated";
import { isWifiPassword } from "../../network/password.ts";
import styles from "./Network.module.css";
import { PasswordField } from "./PasswordField.tsx";

/** The longest name of a Wi-Fi, in bytes of UTF-8. */
const SSID_MAX_BYTES = 32;

type OtherNetworkFormProps = {
  busy: boolean;
  saveOnly: boolean;
  onChoose: (choice: ChooseNetworkIn) => void;
  onCancel: () => void;
};

/** « Autre réseau… »: a network that does not announce its name, typed by hand. */
export function OtherNetworkForm({ busy, saveOnly, onChoose, onCancel }: OtherNetworkFormProps) {
  const nameId = useId();
  const securityName = useId();
  const tooLongId = useId();
  const [ssid, setSsid] = useState("");
  const [protectedByPassword, setProtectedByPassword] = useState(true);
  const [password, setPassword] = useState("");
  const [shown, setShown] = useState(false);
  const tooLong = new TextEncoder().encode(ssid).length > SSID_MAX_BYTES;
  const ready = !busy && ssid !== "" && !tooLong && (!protectedByPassword || isWifiPassword(password));
  const send = (event: FormEvent) => {
    event.preventDefault();
    if (ready) {
      onChoose(protectedByPassword ? { ssid, password, hidden: true } : { ssid, hidden: true });
      setPassword("");
      setShown(false);
    }
  };
  return (
    <form className={styles.form} aria-label="Autre réseau" onSubmit={send}>
      <p className={styles.hint}>
        Partage de connexion d'un iPhone ? Ouvre l'écran «&nbsp;Partage de connexion&nbsp;» sur l'iPhone, puis
        choisis-le dans la liste : l'apostrophe de son nom se tape mal.
      </p>
      <div className={styles.field}>
        <label htmlFor={nameId}>Nom du réseau</label>
        <input
          id={nameId}
          value={ssid}
          autoFocus
          autoComplete="off"
          autoCapitalize="none"
          autoCorrect="off"
          spellCheck={false}
          aria-invalid={tooLong}
          aria-describedby={tooLong ? tooLongId : undefined}
          onChange={(event) => setSsid(event.target.value)}
        />
        {tooLong && (
          <span id={tooLongId} className={styles.reason}>
            Ce nom est trop long pour un réseau Wi-Fi.
          </span>
        )}
      </div>
      {/* Two radios, not a `<select>`: WebKit draws it half as high as the other fields. */}
      <fieldset className={styles.security}>
        <legend>Sécurité</legend>
        {[true, false].map((value) => (
          <label key={String(value)}>
            <input
              type="radio"
              name={securityName}
              checked={protectedByPassword === value}
              onChange={() => {
                setProtectedByPassword(value);
                setPassword("");
              }}
            />
            {value ? "Protégé par mot de passe" : "Ouvert, sans mot de passe"}
          </label>
        ))}
      </fieldset>
      {protectedByPassword && (
        <PasswordField value={password} onChange={setPassword} shown={shown} onShown={setShown} />
      )}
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
