import { signalBars } from "../../network/signal.ts";
import styles from "./Network.module.css";

/** The words of each number of bars, for a screen reader. */
const WORDS = ["très faible", "faible", "moyen", "bon", "excellent"];

/** The strength of a network as four bars, said in words to a screen reader. */
export function SignalBars({ signal }: { signal: number }) {
  const bars = signalBars(signal);
  return (
    <svg className={styles.bars} viewBox="0 0 19 16" role="img" aria-label={`signal ${WORDS[bars]}`}>
      {[1, 2, 3, 4].map((bar) => (
        <rect key={bar} x={(bar - 1) * 5} y={16 - bar * 4} width="4" height={bar * 4} opacity={bar > bars ? 0.25 : 1} />
      ))}
    </svg>
  );
}
