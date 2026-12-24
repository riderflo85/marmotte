import { useCallback, useEffect, useState } from "react";

import { getPairing, type PairedOut } from "../../api/generated";
import { refusalText } from "../../api/refusals.ts";
import { cleanDeviceName, getDeviceName, setDeviceName } from "../../device/identity.ts";
import { defaultDeviceName, mustInstallToOwn, type Platform } from "../../device/platform.ts";
import { StepTitle } from "../StepTitle.tsx";
import styles from "../WelcomeFlow.module.css";
import { CreateNestForm } from "./CreateNestForm.tsx";
import { JoinNestForm } from "./JoinNestForm.tsx";
import { RecoverForm } from "./RecoverForm.tsx";

/**
 * Whether a nest exists, asked to the babyphone: `null` while it is asked. A plain request, not a TanStack query: the
 * cache is emptied when the app learns that the device is not paired, which would leave the query waiting for ever.
 *
 * `reread` asks again (the hidden button may have wiped the nest); no answer to it changes nothing.
 */
function useNestExists() {
  const [exists, setExists] = useState<boolean | null>(null);
  const [failed, setFailed] = useState(false);
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let gone = false;
    void getPairing({ throwOnError: true }).then(
      ({ data }) => {
        if (!gone) {
          setExists(data.nest_exists);
        }
      },
      () => {
        if (!gone) {
          setFailed(true);
        }
      },
    );
    return () => {
      gone = true;
    };
  }, [attempt]);
  const reread = useCallback((): void => {
    void getPairing({ throwOnError: true }).then(
      ({ data }) => {
        setFailed(false);
        setExists(data.nest_exists);
      },
      () => {},
    );
  }, []);
  const retry = (): void => {
    setFailed(false);
    setAttempt((current) => current + 1);
  };
  return { exists, failed, retry, reread, setExists };
}

type PairingStepProps = {
  platform: Platform;
  /** Where the name of the device is kept once it is in the nest. */
  storage: Storage | null;
  /**
   * The device is in the nest (`paired` is `null` when only the state said it); `created` when the nest was made just
   * now.
   */
  onPaired: (paired: PairedOut | null, created: boolean) => void;
  /** Back to the installation, which must come first here. */
  onInstall: () => void;
};

/** The pairing of the device: create the nest when there is none, join it, or come back as super admin. */
export function PairingStep({ platform, storage, onPaired, onInstall }: PairingStepProps) {
  const { exists, failed, retry, reread, setExists } = useNestExists();
  /** A request is being sent: the form stays, its answer must not be lost. */
  const [busy, setBusy] = useState(false);
  const [recovering, setRecovering] = useState(false);
  /** Somebody else created the nest while the form was open. */
  const [beaten, setBeaten] = useState(false);
  const [deviceName, onDeviceName] = useState(
    () => (storage === null ? null : getDeviceName(storage)) ?? defaultDeviceName(platform.kind),
  );

  const enter = (paired: PairedOut | null, created: boolean): void => {
    if (storage !== null) {
      setDeviceName(storage, cleanDeviceName(deviceName));
    }
    onPaired(paired, created);
  };
  const form = { deviceName, onDeviceName, onBusy: setBusy, onRefused: reread };

  // An installed app resumes where it was, without loading again.
  // https://developer.mozilla.org/en-US/docs/Web/API/Document/visibilitychange_event
  useEffect(() => {
    const onChange = (): void => {
      if (document.visibilityState === "visible" && !busy) {
        reread();
      }
    };
    document.addEventListener("visibilitychange", onChange);
    return () => document.removeEventListener("visibilitychange", onChange);
  }, [busy, reread]);

  if (failed) {
    return (
      <>
        <StepTitle key="failed">Le nid</StepTitle>
        <p role="alert">Le babyphone ne répond pas.</p>
        <div className={styles.actions}>
          <button type="button" className={styles.primary} onClick={retry}>
            Réessayer
          </button>
        </div>
      </>
    );
  }
  if (exists === null) {
    return <p role="status">Recherche du babyphone…</p>;
  }
  // Creating the nest and coming back as super admin need the installed app on a phone or a tablet.
  if ((!exists || recovering) && mustInstallToOwn(platform)) {
    return (
      <>
        <StepTitle key="install">Installe d'abord Marmotte sur cet appareil</StepTitle>
        <p>Puis ouvre-la depuis son icône : le super admin doit passer par l'app installée.</p>
        <div className={styles.actions}>
          <button type="button" className={styles.primary} onClick={onInstall}>
            Revenir à l'installation
          </button>
          {exists && (
            <button type="button" className={styles.secondary} onClick={() => setRecovering(false)}>
              Retour
            </button>
          )}
        </div>
      </>
    );
  }
  if (!exists) {
    return (
      <CreateNestForm
        {...form}
        onPaired={(paired) => enter(paired, true)}
        onNestExists={() => {
          setBeaten(true);
          setExists(true);
        }}
      />
    );
  }
  if (recovering) {
    return (
      <RecoverForm
        {...form}
        onPaired={(paired) => enter(paired, false)}
        onBack={() => setRecovering(false)}
        backDisabled={busy}
      />
    );
  }
  return (
    <>
      <StepTitle key="join">Rejoindre le nid</StepTitle>
      {beaten && <p role="alert">{refusalText("nest_exists")}</p>}
      <p>Sur un appareil du nid, demande une invitation.</p>
      {platform.iosNotInstalled && (
        <p className={styles.warning}>
          Dans Safari, cet accès prend une place dans le nid. L'app installée ensuite sera à appairer à part.
        </p>
      )}
      <JoinNestForm {...form} onPaired={(paired) => enter(paired, false)} />
      <button type="button" className={styles.link} disabled={busy} onClick={() => setRecovering(true)}>
        Je suis le super admin et je n'ai plus d'appareil
      </button>
    </>
  );
}
