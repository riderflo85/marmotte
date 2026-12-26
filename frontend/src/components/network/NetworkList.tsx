import { useId, useRef, useState } from "react";

import type { ChooseNetworkIn, NearbyNetworkOut } from "../../api/generated";
import styles from "./Network.module.css";
import { NetworkDetails } from "./NetworkDetails.tsx";
import { OtherNetworkForm } from "./OtherNetworkForm.tsx";
import { PasswordForm } from "./PasswordForm.tsx";
import { SignalBars } from "./SignalBars.tsx";

/** Why a network that cannot be joined is greyed: a company network, or else WEP. */
function unsupportedReason(security: string): string {
  return security.includes("802.1X")
    ? "Réseau d'entreprise : le babyphone ne peut pas le rejoindre."
    : "Sécurité WEP, trop ancienne : le babyphone ne peut pas le rejoindre.";
}

type NetworkRowProps = {
  network: NearbyNetworkOut;
  busy: boolean;
  /** Whether its password is being asked. */
  asking: boolean;
  saveOnly: boolean;
  onAsk: () => void;
  onCancel: () => void;
  onChoose: (choice: ChooseNetworkIn) => void;
};

/** One network in range: the button that chooses it, « ⓘ », and its password when it takes one. */
function NetworkRow({ network, busy, asking, saveOnly, onAsk, onCancel, onChoose }: NetworkRowProps) {
  const { ssid, kind, saved, security } = network;
  const buttonRef = useRef<HTMLButtonElement>(null);
  const detailsId = useId();
  const [detailed, setDetailed] = useState(false);
  const unsupported = kind === "unsupported";
  // A saved network cannot be saved again (`network_known`).
  const unchoosable = unsupported || (saveOnly && saved);
  const choose = () => {
    // A saved network is tried with the password the babyphone has.
    if (saved || kind === "open") {
      onChoose({ ssid });
    } else {
      onAsk();
    }
  };
  return (
    <li className={styles.network}>
      <div className={styles.row}>
        <button ref={buttonRef} type="button" className={styles.choose} disabled={busy || unchoosable} onClick={choose}>
          <span className={styles.head}>
            <span className={styles.name}>{ssid}</span>{" "}
            {kind !== "open" && (
              <span role="img" aria-label="protégé">
                🔒
              </span>
            )}{" "}
            <SignalBars signal={network.signal} />
          </span>{" "}
          <span className={styles.meta}>
            {saved && "Enregistré · "}
            {network.has_5ghz ? "5 GHz" : "2,4 GHz · l'image peut se figer"}
          </span>
          {unsupported && <span className={styles.reason}>{unsupportedReason(security)}</span>}
        </button>
        <button
          type="button"
          className={styles.info}
          aria-label={`Détails de ${ssid}`}
          aria-expanded={detailed}
          aria-controls={detailed ? detailsId : undefined}
          onClick={() => setDetailed(!detailed)}
        >
          ⓘ
        </button>
      </div>
      {detailed && <NetworkDetails id={detailsId} network={network} />}
      {asking && !unchoosable && (
        <PasswordForm
          ssid={ssid}
          busy={busy}
          saveOnly={saveOnly}
          onSubmit={(password) => onChoose({ ssid, password })}
          onCancel={() => {
            onCancel();
            buttonRef.current?.focus();
          }}
        />
      )}
    </li>
  );
}

type NetworkListProps = {
  /** The networks in range, in the order of the babyphone. */
  networks: NearbyNetworkOut[];
  scanning: boolean;
  /** Something is being sent to the babyphone: nothing else can be chosen. */
  busy: boolean;
  /** A network whose password was refused: it is asked again. Read when the list appears. */
  retrySsid?: string;
  /** The choice only saves the network, for later: the babyphone stays on the one it is on. */
  saveOnly?: boolean;
  onScan: () => void;
  onChoose: (choice: ChooseNetworkIn) => void;
};

/**
 * The networks around the babyphone, to choose one. It asks nothing of the babyphone itself, so that the setup page and
 * the app share it. A password lives only in its form.
 */
export function NetworkList({
  networks,
  scanning,
  busy,
  retrySsid,
  saveOnly = false,
  onScan,
  onChoose,
}: NetworkListProps) {
  const warningId = useId();
  const otherRef = useRef<HTMLButtonElement>(null);
  const [asking, setAsking] = useState<string | null>(retrySsid ?? null);
  const [other, setOther] = useState(false);
  // A hidden network is in no list: its password is asked above it.
  const [unlisted, setUnlisted] = useState<string | null>(() =>
    retrySsid === undefined || networks.some((network) => network.ssid === retrySsid) ? null : retrySsid,
  );
  const ask = (ssid: string | null) => {
    setAsking(ssid);
    setOther(false);
    setUnlisted(null);
  };
  return (
    <div className={styles.list}>
      <div className={styles.search}>
        <p id={warningId} className={styles.hint}>
          {saveOnly
            ? "L'image peut se figer un instant pendant la recherche."
            : "Le Wi-Fi peut se couper un instant pendant la recherche."}
        </p>
        <button
          type="button"
          className={styles.info}
          aria-label="Relancer la recherche"
          aria-describedby={warningId}
          disabled={busy || scanning}
          onClick={onScan}
        >
          ↻
        </button>
      </div>
      {scanning && (
        <p role="status" className={styles.hint}>
          Recherche des réseaux…
        </p>
      )}
      {unlisted !== null && (
        <section className={styles.network}>
          <h2 className={styles.name}>{unlisted}</h2>
          <PasswordForm
            ssid={unlisted}
            busy={busy}
            saveOnly={saveOnly}
            onSubmit={(password) => onChoose({ ssid: unlisted, password, hidden: true })}
            onCancel={() => {
              ask(null);
              otherRef.current?.focus();
            }}
          />
        </section>
      )}
      {/* `role="list"`: Safari no longer announces a list whose bullets are hidden (`list-style: none`). */}
      <ul className={styles.networks} role="list">
        {networks.map((network) => (
          <NetworkRow
            key={network.id}
            network={network}
            busy={busy}
            asking={asking === network.ssid}
            saveOnly={saveOnly}
            onAsk={() => ask(network.ssid)}
            onCancel={() => ask(null)}
            onChoose={onChoose}
          />
        ))}
      </ul>
      <button
        ref={otherRef}
        type="button"
        className={styles.secondary}
        aria-expanded={other}
        onClick={() => {
          ask(null);
          setOther(true);
        }}
      >
        Autre réseau…
      </button>
      {other && (
        <OtherNetworkForm
          busy={busy}
          saveOnly={saveOnly}
          onChoose={onChoose}
          onCancel={() => {
            setOther(false);
            otherRef.current?.focus();
          }}
        />
      )}
    </div>
  );
}
