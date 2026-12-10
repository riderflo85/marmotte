import { useEffect, useRef, useState } from "react";

import {
  cleanDeviceName,
  getDeviceName,
  limitDeviceName,
  MAX_DEVICE_NAME_LENGTH,
  setDeviceName,
  setWelcomeDone,
} from "../device/identity.ts";
import { promptInstall } from "../device/install.ts";
import { notificationsEnabled, type PushEnv } from "../device/notifications.ts";
import { defaultDeviceName, detectCurrentPlatform, type Platform } from "../device/platform.ts";
import { firstWelcomeStep, welcomeSteps } from "../device/welcomeSteps.ts";
import { NotificationsPanel } from "./NotificationsPanel.tsx";
import { useCanPromptInstall } from "./useCanPromptInstall.ts";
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
};

/**
 * The first launch of the app on a device, in three steps (the first is skipped when the app is installed):
 * 1. the installation;
 * 2. the name of the device, proposed from its kind;
 * 3. the notifications, with "Plus tard" for those who do not want them now.
 *
 * The name goes to the device storage as soon as it is chosen; the end of the flow remembers that the first launch is
 * over, then tells `onDone`. A page that reloads before the end (on iOS, touching a notification opens the address of
 * the app itself) resumes where the parent was: a device that kept a name starts at the notifications.
 */
export function WelcomeFlow({ onDone, platform, env }: WelcomeFlowProps) {
  const pushEnv = usePushEnv(env);
  const [device] = useState<Platform>(() => platform ?? detectCurrentPlatform());
  // The name that the device kept: the parent confirmed it (the name step is the only one that stores it) before a reload.
  const [storedName] = useState<string | null>(() => {
    const stored = pushEnv.storage === null ? null : getDeviceName(pushEnv.storage);
    return stored === null || cleanDeviceName(stored) === "" ? null : cleanDeviceName(stored);
  });
  const [steps] = useState(() => welcomeSteps(device.installed));
  const [index, setIndex] = useState(() =>
    steps.indexOf(firstWelcomeStep({ installed: device.installed, nameStored: storedName !== null })),
  );
  const [name, setName] = useState<string>(() => storedName ?? defaultDeviceName(device.kind));
  const [enabled, setEnabled] = useState<boolean>(() => notificationsEnabled(pushEnv));
  const step = steps[index];

  // After a step, the focus goes to the title of the next one: the button that was pressed is gone.
  const titleRef = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    titleRef.current?.focus();
  }, [index]);

  const next = (): void => setIndex((current) => Math.min(current + 1, steps.length - 1));
  const cleanName = cleanDeviceName(name);

  const confirmName = (): void => {
    if (pushEnv.storage !== null) {
      setDeviceName(pushEnv.storage, cleanName);
    }
    setName(cleanName);
    next();
  };

  const finish = (): void => {
    if (pushEnv.storage !== null) {
      setWelcomeDone(pushEnv.storage);
    }
    onDone();
  };

  return (
    <div className={styles.flow}>
      <h1>Bienvenue</h1>
      <p className={styles.progress}>{`Étape ${index + 1} sur ${steps.length}`}</p>

      {step === "install" && (
        <section>
          <h2 ref={titleRef} tabIndex={-1}>
            Installer Marmotte
          </h2>
          <InstallStep platform={device} onNext={next} />
        </section>
      )}

      {step === "name" && (
        <section>
          <h2 ref={titleRef} tabIndex={-1}>
            Le nom de cet appareil
          </h2>
          <p>Il s'affichera dans la liste des appareils du babyphone.</p>
          <label className={styles.field}>
            <span>Nom de l'appareil</span>
            {/* A name is limited (`MAX_DEVICE_NAME_LENGTH`): `maxLength` limits what is typed, `limitDeviceName` what is pasted. */}
            {/* https://developer.mozilla.org/en-US/docs/Web/HTML/Reference/Attributes/maxlength */}
            <input
              type="text"
              value={name}
              maxLength={MAX_DEVICE_NAME_LENGTH}
              autoComplete="off"
              onChange={(event) => setName(limitDeviceName(event.target.value))}
            />
          </label>
          <div className={styles.actions}>
            <button type="button" className={styles.primary} disabled={cleanName === ""} onClick={confirmName}>
              Continuer
            </button>
          </div>
        </section>
      )}

      {step === "notifications" && (
        <section>
          <h2 ref={titleRef} tabIndex={-1}>
            Les notifications
          </h2>
          <p>
            Quand le babyphone entend des pleurs, il envoie une notification aux appareils qui reçoivent les alertes :
            c'est elle qui te prévient quand l'app est fermée.
          </p>
          <NotificationsPanel name={cleanName} platform={device} env={pushEnv} onEnabled={() => setEnabled(true)} />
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
