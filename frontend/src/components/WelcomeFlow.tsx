import { useCallback, useState, useSyncExternalStore } from "react";

import { setWelcomeDone } from "../device/identity.ts";
import { promptInstall } from "../device/install.ts";
import type { PushEnv } from "../device/notifications.ts";
import { detectCurrentPlatform, type Platform } from "../device/platform.ts";
import { firstWelcomeStep, welcomeSteps } from "../device/welcomeSteps.ts";
import { pairing } from "../services.ts";
import type { PairingStore } from "../state/pairing.ts";
import { NotificationsPanel } from "./NotificationsPanel.tsx";
import { PairingStep } from "./pairing/PairingStep.tsx";
import { StepTitle } from "./StepTitle.tsx";
import { useCanPromptInstall } from "./useCanPromptInstall.ts";
import { useNotificationsEnabled } from "./useDeviceNotifications.ts";
import { usePushEnv } from "./usePushEnv.ts";
import styles from "./WelcomeFlow.module.css";

type InstallStepProps = {
  /** The device this runs on: an iPhone or an iPad in Safari gets the guide of the installation. */
  platform: Platform;
  /** The parent goes on: installed, or not. */
  onNext: () => void;
};

/**
 * The installation: the guide of Safari on an iPhone or an iPad (where the app must be on the home screen to get the
 * notifications), the "Installer" button where the browser offers the installation, and always "Continuer sans
 * installer".
 */
function InstallStep({ platform, onNext }: InstallStepProps) {
  const canInstall = useCanPromptInstall();
  const install = (): void => {
    // The prompt of the browser must be asked inside the tap: nothing is awaited before it.
    void promptInstall().then(onNext);
  };
  return (
    <>
      {platform.iosNotInstalled ? (
        <>
          <p>Pour recevoir les notifications, Marmotte doit être installée sur l'écran d'accueil. Dans Safari :</p>
          <ol className={styles.guide}>
            <li>Touche le bouton Partager (le carré avec une flèche vers le haut).</li>
            <li>Choisis « Sur l'écran d'accueil ».</li>
            <li>Laisse « Ouvrir comme app web » activé, puis touche « Ajouter ».</li>
            <li>Ouvre ensuite Marmotte depuis son icône sur l'écran d'accueil.</li>
          </ol>
          <p className={styles.warning}>
            Sans installation, les notifications ne marcheront pas : le live marchera quand même.
          </p>
        </>
      ) : canInstall ? (
        <p>Installe Marmotte pour l'ouvrir comme une app, sans la barre du navigateur.</p>
      ) : (
        <p>Marmotte s'installe comme une app : si ton navigateur le propose, utilise son menu.</p>
      )}
      <div className={styles.actions}>
        {canInstall && (
          <button type="button" className={styles.primary} onClick={install}>
            Installer
          </button>
        )}
        <button type="button" className={canInstall ? styles.secondary : styles.primary} onClick={onNext}>
          Continuer sans installer
        </button>
      </div>
    </>
  );
}

type WelcomeFlowProps = {
  /** The first launch is over (the parent finished, or put the notifications off): the app applies its opening rule. */
  onDone: () => void;
  /** The device this runs on (the one of the browser by default). A test gives its own. */
  platform?: Platform;
  /** What the first launch uses of the browser (the real one by default). A test gives its own. */
  env?: PushEnv;
  /** The pairing of this device (the one of the app by default). A test gives its own. */
  store?: PairingStore;
};

/**
 * The first launch of the app on a device, in three steps (the first is skipped when the app is installed):
 * 1. the installation;
 * 2. the pairing of the device, with its name: there is no way past it;
 * 3. the notifications, with "Plus tard" for those who do not want them now.
 *
 * The end of the flow remembers that the first launch is over, then tells `onDone`. A page that reloads before the end
 * (on iOS, touching a notification opens the address of the app itself) resumes where the parent was: a paired device
 * is at the notifications.
 */
export function WelcomeFlow({ onDone, platform, env, store = pairing }: WelcomeFlowProps) {
  const pushEnv = usePushEnv(env);
  const [device] = useState<Platform>(() => platform ?? detectCurrentPlatform());
  // https://react.dev/reference/react/useSyncExternalStore
  const subscribe = useCallback((listener: () => void) => store.subscribe(listener), [store]);
  const status = useSyncExternalStore(subscribe, () => store.snapshot());
  const [pastInstall, setPastInstall] = useState(device.installed);
  /** The nest was just created: the security code is to be noted before going on. */
  const [reminder, setReminder] = useState(false);
  const [replacedRecipient, setReplacedRecipient] = useState(false);
  const enabled = useNotificationsEnabled(pushEnv);
  // Until the babyphone answered, a device paired before counts as paired: a reload must not ask it again.
  const paired = status === "paired" || (status === "unknown" && store.wasPaired());
  const step = reminder ? "pairing" : firstWelcomeStep({ installed: pastInstall, paired });
  const steps = welcomeSteps(device.installed);

  const finish = (): void => {
    if (pushEnv.storage !== null) {
      setWelcomeDone(pushEnv.storage);
    }
    onDone();
  };

  return (
    <div className={styles.flow}>
      <h1>Bienvenue</h1>
      <p className={styles.progress}>{`Étape ${steps.indexOf(step) + 1} sur ${steps.length}`}</p>

      {step === "install" && (
        <section>
          <StepTitle>Installer Marmotte</StepTitle>
          <InstallStep platform={device} onNext={() => setPastInstall(true)} />
        </section>
      )}

      {step === "pairing" && !reminder && (
        <section>
          <PairingStep
            platform={device}
            storage={pushEnv.storage}
            onInstall={() => setPastInstall(false)}
            onPaired={(entered, created) => {
              setReminder(created);
              setReplacedRecipient(entered?.receives_alerts ?? false);
              store.markPaired();
            }}
          />
        </section>
      )}

      {reminder && (
        <section>
          <StepTitle>Note le code de sécurité</StepTitle>
          <p>L'app ne le montrera plus. Il sera demandé à chaque nouvel appareil.</p>
          <p>
            Ajoute aussi un deuxième appareil à ton nom : si tu perds celui-ci, tu gardes la main sur le nid depuis
            l'autre.
          </p>
          <div className={styles.actions}>
            <button type="button" className={styles.primary} onClick={() => setReminder(false)}>
              J'ai noté le code
            </button>
          </div>
        </section>
      )}

      {step === "notifications" && (
        <section>
          <StepTitle>Les notifications</StepTitle>
          {replacedRecipient && (
            <p className={styles.warning}>
              L'appareil remplacé recevait les alertes. Active les notifications pour les recevoir ici.
            </p>
          )}
          <p>
            Quand le babyphone entend des pleurs, il envoie une notification aux appareils qui reçoivent les alertes :
            c'est elle qui te prévient quand l'app est fermée.
          </p>
          <NotificationsPanel platform={device} env={pushEnv} />
          <p className={styles.advice}>
            Si ton téléphone est en « Ne pas déranger » ou dans un mode « Concentration », autorise Marmotte à t'envoyer
            des notifications dans ces modes : sans cela, une alerte pourrait arriver sans bruit.
          </p>
          <div className={styles.actions}>
            {enabled ? (
              <button type="button" className={styles.primary} onClick={finish}>
                Terminer
              </button>
            ) : (
              <button type="button" className={styles.secondary} onClick={finish}>
                Plus tard
              </button>
            )}
          </div>
        </section>
      )}
    </div>
  );
}
