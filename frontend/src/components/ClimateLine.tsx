import { ClimateLevel, type ClimateOut } from "../api/generated";
import { humidityText, temperatureText, timeOfAge } from "../state/climate.ts";
import styles from "./ClimateLine.module.css";

/** The mark and the word that double the colour (NF-09): a shape of its own for each level, for those who see no colour. */
const LEVELS: Record<ClimateLevel, { mark: string; word: string }> = {
  green: { mark: "●", word: "idéal" },
  yellow: { mark: "▲", word: "acceptable" },
  // U+FE0E: drawn as text, in the colour of the level, not as the emoji of the phone.
  orange: { mark: "⚠\uFE0E", word: "à corriger" },
};

/** One measure: its mark (not read), its figure, and the word of its level (read, not seen). */
function Value({ text, level }: { text: string; level: ClimateLevel }) {
  return (
    <span className={styles.value} data-level={level}>
      <span className={styles.mark} aria-hidden="true">{`${LEVELS[level].mark} `}</span>
      {text}
      <span className={styles.visuallyHidden}>{`, ${LEVELS[level].word}`}</span>
    </span>
  );
}

type ClimateLineProps = {
  climate: ClimateOut;
  /** When the state was received (ms): the age of the measure counts from there. */
  receivedAt: number;
  /** Over the image of the live: no time, and nothing at all without a sensor. */
  compact?: boolean;
  /** Greyed, as the title of the live when the state is old. */
  stale?: boolean;
};

/** The temperature and the humidity of the room, each in its colour. */
export function ClimateLine({ climate, receivedAt, compact = false, stale }: ClimateLineProps) {
  const { temperature_c, temperature_level, humidity, humidity_level, age_s } = climate;
  if (
    temperature_c === null ||
    temperature_level === null ||
    humidity === null ||
    humidity_level === null ||
    age_s === null
  ) {
    return compact ? null : <p className={styles.unavailable}>Capteur indisponible</p>;
  }
  return (
    <p className={compact ? styles.compact : styles.line} data-stale={stale}>
      <Value text={temperatureText(temperature_c)} level={temperature_level} />
      <Value text={humidityText(humidity)} level={humidity_level} />
      {!compact && <span className={styles.time}>{`mesuré à ${timeOfAge(receivedAt, age_s)}`}</span>}
    </p>
  );
}
