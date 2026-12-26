import type { NearbyNetworkOut } from "../../api/generated";
import styles from "./Network.module.css";

/** What « ⓘ » shows of a network. */
export function NetworkDetails({ network, id }: { network: NearbyNetworkOut; id?: string }) {
  return (
    <dl id={id} className={styles.details}>
      <dt>Signal</dt>
      <dd>{network.signal} %</dd>
      <dt>Canal</dt>
      <dd>{network.channel}</dd>
      <dt>Débit</dt>
      <dd>{network.rate}</dd>
      <dt>Sécurité</dt>
      <dd>{network.security || "Aucune"}</dd>
    </dl>
  );
}
