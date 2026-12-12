import type { SoundState } from "../live/sound.ts";
import styles from "./SoundButton.module.css";

type SoundButtonProps = {
  /** Where the sound stands: on, muted for this live, or muted and kept by the device. */
  state: SoundState;
  /** The parent pressed the button: the sound goes to the next state (`nextSoundState`). */
  onPress: () => void;
};

/** What each state looks like and says (provisional icons and texts: lot 12). */
const LOOK: Record<SoundState, { icon: string; label: string }> = {
  on: { icon: "🔊", label: "Son : activé" },
  muted: { icon: "🔇", label: "Son : coupé pour ce live" },
  "kept-muted": { icon: "🔕", label: "Son : coupé et gardé" },
};

/** The single button of the sound of the live, with its three states: sound, muted for this live, muted and kept. */
export function SoundButton({ state, onPress }: SoundButtonProps) {
  const { icon, label } = LOOK[state];
  return (
    <button type="button" className={styles.button} aria-label={label} title={label} onClick={onPress}>
      <span aria-hidden="true">{icon}</span>
    </button>
  );
}
