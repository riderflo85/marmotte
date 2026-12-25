import { type InputHTMLAttributes, useId, useState } from "react";

import { limitDeviceName, MAX_DEVICE_NAME_LENGTH } from "../../device/identity.ts";
import styles from "../WelcomeFlow.module.css";

/** The longest security code the babyphone takes. */
const SECURITY_CODE_MAX_LENGTH = 128;

/** The longest drawn code as typed, with its spaces and dashes. */
const DRAWN_CODE_MAX_LENGTH = 40;

/** What the babyphone refuses in a name: control characters and line breaks, which a paste can bring. */
const REFUSED_IN_A_NAME = /[\p{Cc}\u2028\u2029]/gu;

type FieldProps = {
  label: string;
  value: string;
  onChange: (value: string) => void;
  /** A line of help under the field. */
  hint?: string;
};

/** A field with its label. No `name` attribute: a value can never end up in an address. */
function Field({
  label,
  value,
  onChange,
  hint,
  type = "text",
  ...input
}: FieldProps & Omit<InputHTMLAttributes<HTMLInputElement>, "onChange" | "value">) {
  const id = useId();
  const hintId = useId();
  const [shown, setShown] = useState(false);
  const secret = type === "password";
  return (
    <div className={styles.field}>
      <label htmlFor={id}>{label}</label>
      <div className={styles.control}>
        <input
          {...input}
          id={id}
          type={secret && shown ? "text" : type}
          value={value}
          autoComplete="off"
          aria-describedby={hint === undefined ? undefined : hintId}
          onChange={(event) => onChange(event.target.value)}
        />
        {secret && (
          <button
            type="button"
            className={styles.secondary}
            // Two of them on one screen: each names its field.
            aria-label={`Afficher : ${label}`}
            aria-controls={id}
            aria-pressed={shown}
            onClick={() => setShown((current) => !current)}
          >
            Afficher
          </button>
        )}
      </div>
      {hint !== undefined && (
        <span id={hintId} className={styles.hint}>
          {hint}
        </span>
      )}
    </div>
  );
}

/** The name of a nest, of a person or of a device. */
export function NameField({ onChange, ...field }: FieldProps) {
  return (
    <Field
      {...field}
      // https://developer.mozilla.org/en-US/docs/Web/HTML/Reference/Attributes/maxlength
      maxLength={MAX_DEVICE_NAME_LENGTH}
      onChange={(typed) => onChange(limitDeviceName(typed.replace(REFUSED_IN_A_NAME, "")))}
    />
  );
}

/** A code drawn by the babyphone (label, invitation): typed in capitals, never corrected. */
export function CodeField(field: FieldProps) {
  return (
    <Field
      {...field}
      maxLength={DRAWN_CODE_MAX_LENGTH}
      // https://developer.mozilla.org/en-US/docs/Web/HTML/Reference/Global_attributes/autocapitalize
      autoCapitalize="characters"
      autoCorrect="off"
      spellCheck={false}
    />
  );
}

/** The security code: hidden until « Afficher », and taken as typed. */
export function SecretField(field: FieldProps) {
  return (
    <Field
      {...field}
      type="password"
      maxLength={SECURITY_CODE_MAX_LENGTH}
      autoCapitalize="none"
      autoCorrect="off"
      spellCheck={false}
    />
  );
}
