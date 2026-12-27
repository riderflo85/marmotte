import { useId } from "react";

import styles from "./Network.module.css";

type PasswordFieldProps = {
  value: string;
  onChange: (value: string) => void;
  /** Whether « Voir » shows the password. */
  shown: boolean;
  onShown: (shown: boolean) => void;
  autoFocus?: boolean;
};

/** The password of a Wi-Fi: hidden until « Voir ». No `name`: it can never end up in an address. */
export function PasswordField({ value, onChange, shown, onShown, autoFocus }: PasswordFieldProps) {
  const id = useId();
  return (
    <div className={styles.field}>
      <label htmlFor={id}>Mot de passe</label>
      <div className={styles.control}>
        <input
          id={id}
          type={shown ? "text" : "password"}
          value={value}
          autoFocus={autoFocus}
          autoComplete="off"
          autoCapitalize="none"
          autoCorrect="off"
          spellCheck={false}
          onChange={(event) => onChange(event.target.value)}
        />
        <button
          type="button"
          className={styles.secondary}
          aria-label="Voir le mot de passe"
          aria-controls={id}
          aria-pressed={shown}
          onClick={() => onShown(!shown)}
        >
          Voir
        </button>
      </div>
    </div>
  );
}
