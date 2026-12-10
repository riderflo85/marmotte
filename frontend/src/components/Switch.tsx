import styles from "./Switch.module.css";

type SwitchProps = {
  /** Whether the switch is on. */
  checked: boolean;
  /** The parent flips the switch: `checked` is the position it asks for. */
  onChange: (checked: boolean) => void;
  /** A switch that cannot be flipped is greyed. Its reason is given with `aria-describedby`. */
  disabled?: boolean;
  /** The ids of the elements that name the switch: its label, and what tells it apart from the others of the screen. */
  "aria-labelledby"?: string;
  /** The id of the element that explains the switch (why it is greyed, what it does). */
  "aria-describedby"?: string;
};

/**
 * A switch: a native checkbox with the role `switch`, drawn as one. It is controlled: the position shown is `checked`,
 * whatever the parent tapped, until the screen gives another (a change that goes through the babyphone is shown when its
 * answer comes). Its label is the caller's, around it (`<label>`) or by `aria-labelledby`.
 *
 * https://developer.mozilla.org/en-US/docs/Web/Accessibility/ARIA/Reference/Roles/switch_role
 */
export function Switch({ checked, onChange, disabled, ...aria }: SwitchProps) {
  return (
    <input
      type="checkbox"
      role="switch"
      className={styles.switch}
      checked={checked}
      disabled={disabled}
      onChange={(event) => onChange(event.target.checked)}
      {...aria}
    />
  );
}
