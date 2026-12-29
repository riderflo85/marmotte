import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type InputHTMLAttributes, type ReactNode, useId, useState } from "react";

import { failureText } from "../api/failureText.ts";
import { patchPhone, type PreferencesPatchIn, Sensitivity } from "../api/generated";
import {
  getNestOptions,
  getPreferencesOptions,
  getPreferencesQueryKey,
  patchPreferencesMutation,
} from "../api/generated/@tanstack/react-query.gen";
import {
  cleanDeviceName,
  getDeviceName,
  limitDeviceName,
  MAX_DEVICE_NAME_LENGTH,
  setDeviceName,
} from "../device/identity.ts";
import { promptInstall } from "../device/install.ts";
import type { PushEnv } from "../device/notifications.ts";
import { defaultDeviceName, detectCurrentPlatform, type Platform } from "../device/platform.ts";
import { temperatureText } from "../state/climate.ts";
import { useBabyphoneState, useStreamSnapshot } from "../state/hooks.ts";
import {
  ANTI_BURST_PAUSE_MAX_S,
  ANTI_BURST_PAUSE_MIN_S,
  COUNTDOWN_MAX_S,
  COUNTDOWN_MIN_S,
  parseOffset,
  parseWholeSeconds,
  TEMPERATURE_OFFSET_MAX_C,
  TEMPERATURE_OFFSET_MIN_C,
} from "../state/preferenceBounds.ts";
import { isOldState } from "../state/stateStream.ts";
import { NestSettings } from "./nest/NestSettings.tsx";
import { NetworkSettings } from "./network/NetworkSettings.tsx";
import { NotificationsPanel } from "./NotificationsPanel.tsx";
import styles from "./SettingsScreen.module.css";
import { Switch } from "./Switch.tsx";
import { useCanPromptInstall } from "./useCanPromptInstall.ts";
import { usePushEnv } from "./usePushEnv.ts";

/** What the parent reads when a setting could not be saved, for a reason the app has no text for (provisional texts: lot 12). */
const SAVE_FAILURE_TEXT = "Le réglage n'a pas pu être enregistré. Réessaie.";

/** The sensitivities, in the order they are offered, with the word the parent reads. */
const SENSITIVITIES: { value: Sensitivity; label: string }[] = [
  { value: Sensitivity.LOW, label: "Basse" },
  { value: Sensitivity.MEDIUM, label: "Moyenne" },
  { value: Sensitivity.HIGH, label: "Haute" },
];

/**
 * The change of one setting of the babyphone (`PATCH /api/preferences`); once it succeeds, the settings in the cache are
 * read again. The mutation stays pending until they have been (the callback returns the invalidation), so that the
 * screen goes on showing the value being saved until the babyphone's own comes. Each setting has its own: they save
 * independently.
 *
 * https://tanstack.com/query/latest/docs/framework/react/guides/mutations
 * https://tanstack.com/query/latest/docs/framework/react/guides/query-invalidation
 */
function usePatchPreferences() {
  // https://tanstack.com/query/latest/docs/framework/react/reference/useQueryClient
  const queryClient = useQueryClient();
  return useMutation({
    ...patchPreferencesMutation(),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: getPreferencesQueryKey() }),
  });
}

/** A block of the screen with its title, named by it for a screen reader. */
function Section({ title, children }: { title: string; children: ReactNode }) {
  const titleId = useId();
  return (
    <section className={styles.section} aria-labelledby={titleId}>
      <h2 id={titleId}>{title}</h2>
      {children}
    </section>
  );
}

/** The sensitivity of the detection: three choices, saved as soon as one is chosen. */
function SensitivitySetting({ value }: { value: Sensitivity }) {
  const patch = usePatchPreferences();
  const groupName = useId();
  const hintId = useId();
  // The choice being saved is shown until the babyphone gives its own back (a failure shows the old one again).
  const shown = (patch.isPending ? patch.variables?.body.sensitivity : undefined) ?? value;
  return (
    <fieldset className={styles.setting} aria-describedby={hintId}>
      <legend>Sensibilité de la détection</legend>
      <div className={styles.choices}>
        {SENSITIVITIES.map((choice) => (
          <label key={choice.value} className={styles.choice}>
            <input
              type="radio"
              name={groupName}
              value={choice.value}
              checked={shown === choice.value}
              disabled={patch.isPending}
              onChange={() => patch.mutate({ body: { sensitivity: choice.value } })}
            />
            {choice.label}
          </label>
        ))}
      </div>
      <p id={hintId} className={styles.hint}>
        Haute : le babyphone réagit à des pleurs plus faibles. Un cri fort déclenche toujours une alerte.
      </p>
      {patch.isError && (
        <p role="alert" className={styles.error}>
          {failureText(patch.error, SAVE_FAILURE_TEXT)}
        </p>
      )}
    </fieldset>
  );
}

type NumberSettingProps = {
  /** The label of the field. */
  label: string;
  /** What the button that saves says (and is named): the buttons of the screen must be told apart. */
  saveLabel: string;
  /** What the setting does, under the field; the error takes its place. */
  help: string;
  /** What the babyphone shows now, under the help, to compare with: it stays while the field is wrong. */
  current?: string;
  /** Whether `current` comes from an old state: it is then greyed. */
  currentStale?: boolean;
  /** The value the babyphone has. */
  value: number;
  /** The text of the field for a value of the babyphone. */
  format: (value: number) => string;
  /** The value of what is typed, or `null` if the babyphone would refuse it. */
  parse: (text: string) => number | null;
  /** What the field says when `parse` refuses. */
  problem: string;
  /** The kind of the field and what the browser checks in it. */
  input: InputHTMLAttributes<HTMLInputElement>;
  /** The body of the request that sets the value to `next`. */
  toBody: (next: number) => PreferencesPatchIn;
};

/**
 * A number: a field and its own button. What is typed is checked before it is sent (`parse`); refused, the field says
 * why, the button is greyed and nothing is sent. The field shows the value of the babyphone until the parent types, and
 * again once the value typed is saved.
 */
function NumberSetting(props: NumberSettingProps) {
  const { label, saveLabel, help, current, currentStale, value, format, parse, problem, input, toBody } = props;
  const patch = usePatchPreferences();
  const fieldId = useId();
  const helpId = useId();
  const hintId = useId();
  const currentId = useId();
  // What the parent typed, or `null` while the field shows the value of the babyphone.
  const [typed, setTyped] = useState<string | null>(null);
  const text = typed ?? format(value);
  const next = parse(text);
  const invalid = typed !== null && next === null;
  const changed = next !== null && next !== value;
  const describedBy = [invalid ? hintId : helpId, current && currentId].filter(Boolean).join(" ");

  const save = (): void => {
    if (next !== null) {
      // The field goes back to the setting once it was saved and read again.
      patch.mutate({ body: toBody(next) }, { onSuccess: () => setTyped(null) });
    }
  };

  return (
    <div className={styles.setting}>
      <label htmlFor={fieldId}>{label}</label>
      <div className={styles.row}>
        <input
          {...input}
          id={fieldId}
          value={text}
          aria-invalid={invalid}
          aria-describedby={describedBy}
          onChange={(event) => {
            patch.reset();
            setTyped(event.target.value);
          }}
        />
        <button type="button" className={styles.save} disabled={!changed || patch.isPending} onClick={save}>
          {saveLabel}
        </button>
      </div>
      {invalid ? (
        <p id={hintId} className={styles.problem}>
          {problem}
        </p>
      ) : (
        <p id={helpId} className={styles.hint}>
          {help}
        </p>
      )}
      {current !== undefined && (
        <p id={currentId} className={styles.current} data-stale={currentStale}>
          {current}
        </p>
      )}
      {patch.isSuccess && <p role="status">Enregistré.</p>}
      {patch.isError && (
        <p role="alert" className={styles.error}>
          {failureText(patch.error, SAVE_FAILURE_TEXT)}
        </p>
      )}
    </div>
  );
}

/** What a setting in whole seconds gives `NumberSetting`: the babyphone refuses anything else. */
function wholeSeconds(min: number, max: number) {
  return {
    format: String,
    parse: (text: string) => parseWholeSeconds(text, min, max),
    problem: `La valeur doit être un nombre entier de secondes, de ${min} à ${max} s.`,
    // https://developer.mozilla.org/en-US/docs/Web/HTML/Reference/Elements/input/number
    input: { type: "number", inputMode: "numeric", min, max, step: 1 } as const,
  };
}

/**
 * The correction of the temperature, in °C, next to the temperature shown now, to compare with a thermometer. A text
 * field with the usual keyboard: the numeric one of the iPhone has no minus sign, and a `number` field gives an empty
 * value for « −0,5 ».
 */
function TemperatureOffsetSetting({ value }: { value: number }) {
  const { state } = useBabyphoneState();
  const stale = isOldState(useStreamSnapshot());
  const shownC = state?.climate.temperature_c;
  let current: string | undefined;
  if (shownC !== undefined) {
    current = shownC === null ? "Capteur indisponible" : `Température affichée : ${temperatureText(shownC)}`;
  }
  return (
    <NumberSetting
      label="Correction de la température (en °C)"
      saveLabel="Enregistrer la correction"
      help="De −5 à 5 °C, pour accorder la mesure avec un thermomètre."
      current={current}
      currentStale={stale}
      value={value}
      format={(offset) => String(offset).replace(".", ",")}
      parse={(text) => parseOffset(text, TEMPERATURE_OFFSET_MIN_C, TEMPERATURE_OFFSET_MAX_C)}
      problem="La correction doit être entre −5 et 5 °C, avec un chiffre après la virgule au plus."
      input={{ type: "text", autoComplete: "off" }}
      toBody={(offset) => ({ temperature_offset_c: offset })}
    />
  );
}

/** The camera on demand: a switch, saved as soon as it is flipped. */
function CameraOnDemandSetting({ value }: { value: boolean }) {
  const patch = usePatchPreferences();
  const labelId = useId();
  const hintId = useId();
  const shown = (patch.isPending ? patch.variables?.body.camera_on_demand : undefined) ?? value;
  return (
    <div className={styles.setting}>
      <label className={styles.switchRow}>
        <span id={labelId}>Caméra à la demande</span>
        <Switch
          checked={shown}
          disabled={patch.isPending}
          aria-labelledby={labelId}
          aria-describedby={hintId}
          onChange={(checked) => patch.mutate({ body: { camera_on_demand: checked } })}
        />
      </label>
      <p id={hintId} className={styles.hint}>
        La caméra reste en veille tant qu'aucun parent n'ouvre le live.
      </p>
      {patch.isError && (
        <p role="alert" className={styles.error}>
          {failureText(patch.error, SAVE_FAILURE_TEXT)}
        </p>
      )}
    </div>
  );
}

/**
 * The settings of the babyphone, read from it (`GET /api/preferences`): sensitivity, pause after an alert, countdown of
 * the Sieste, camera on demand and correction of the temperature. A setting that cannot be read is said, with a way to
 * try again.
 */
function BabyphoneSettings() {
  // https://tanstack.com/query/latest/docs/framework/react/reference/useQuery
  const preferences = useQuery(getPreferencesOptions());
  const settings = preferences.data;
  if (settings === undefined) {
    if (!preferences.isError) {
      return <p role="status">Chargement des réglages…</p>;
    }
    return (
      <div className={styles.setting}>
        <p role="alert" className={styles.error}>
          {failureText(
            preferences.error,
            "Les réglages du babyphone n'ont pas pu être lus.",
            "Le babyphone ne répond pas : ses réglages n'ont pas pu être lus.",
          )}
        </p>
        <button
          type="button"
          className={styles.save}
          disabled={preferences.isFetching}
          onClick={() => void preferences.refetch()}
        >
          Réessayer
        </button>
      </div>
    );
  }
  return (
    <>
      <SensitivitySetting value={settings.sensitivity} />
      <NumberSetting
        label="Pause anti-rafale (en secondes)"
        saveLabel="Enregistrer la pause"
        help="Après une alerte, le babyphone attend ce temps avant d'en envoyer une autre (un cri fort passe outre)."
        {...wholeSeconds(ANTI_BURST_PAUSE_MIN_S, ANTI_BURST_PAUSE_MAX_S)}
        value={settings.anti_burst_pause_s}
        toBody={(seconds) => ({ anti_burst_pause_s: seconds })}
      />
      <NumberSetting
        label="Durée du compte à rebours de la Sieste (en secondes)"
        saveLabel="Enregistrer la durée"
        help="Le temps de quitter la chambre avant que la Sieste ne commence."
        {...wholeSeconds(COUNTDOWN_MIN_S, COUNTDOWN_MAX_S)}
        value={settings.countdown_s}
        toBody={(seconds) => ({ countdown_s: seconds })}
      />
      <CameraOnDemandSetting value={settings.camera_on_demand} />
      <TemperatureOffsetSetting value={settings.temperature_offset_c} />
    </>
  );
}

type DeviceNameSettingProps = {
  /** What the notifications use of the browser: the storage that keeps the name and the identifier of the device. */
  env: PushEnv;
  /** The name of this device now. */
  savedName: string;
  /** The name was kept: the screen uses it from now on. */
  onSaved: (name: string) => void;
};

/** What the parent reads once the name is saved. */
const NAME_SENT_TEXT = "Nom enregistré.";

/** What the parent reads when the babyphone did not take the new name, for a reason the app has no text for. */
const RENAME_FAILURE_TEXT = "Le nom n'a pas pu être changé. Réessaie.";

/**
 * The name of this device, as the parents see it in the list of the devices. Saving sends it to the babyphone
 * (`PATCH /api/phones/{id}`, the identifier coming from the nest) and keeps it on the device; a failure keeps neither,
 * so that the parent can try again.
 */
function DeviceNameSetting({ env, savedName, onSaved }: DeviceNameSettingProps) {
  const fieldId = useId();
  const [draft, setDraft] = useState(savedName);
  const queryClient = useQueryClient();
  const cleanName = cleanDeviceName(draft);

  // The save is a mutation: its state tells that it is going on, and that it is done.
  // https://tanstack.com/query/latest/docs/framework/react/reference/useMutation
  const rename = useMutation({
    mutationFn: async (name: string): Promise<void> => {
      // https://tanstack.com/query/latest/docs/reference/QueryClient#queryclientensurequerydata
      const { phone_id } = await queryClient.ensureQueryData(getNestOptions());
      await patchPhone({ path: { phone_id }, body: { name }, throwOnError: true });
      if (env.storage !== null) {
        setDeviceName(env.storage, name);
      }
    },
    onSuccess: (_sent, name) => {
      setDraft(name);
      onSaved(name);
    },
  });

  return (
    <div className={styles.setting}>
      <label htmlFor={fieldId}>Nom de l'appareil</label>
      <div className={styles.row}>
        {/* A name is limited (`MAX_DEVICE_NAME_LENGTH`): `maxLength` limits what is typed, `limitDeviceName` what is pasted. */}
        {/* https://developer.mozilla.org/en-US/docs/Web/HTML/Reference/Attributes/maxlength */}
        <input
          id={fieldId}
          type="text"
          value={draft}
          maxLength={MAX_DEVICE_NAME_LENGTH}
          autoComplete="off"
          onChange={(event) => {
            rename.reset();
            setDraft(limitDeviceName(event.target.value));
          }}
        />
        <button
          type="button"
          className={styles.save}
          disabled={cleanName === "" || cleanName === savedName || rename.isPending}
          onClick={() => rename.mutate(cleanName)}
        >
          Enregistrer le nom
        </button>
      </div>
      {rename.isSuccess && <p role="status">{NAME_SENT_TEXT}</p>}
      {rename.isError && (
        <p role="alert" className={styles.error}>
          {failureText(rename.error, RENAME_FAILURE_TEXT)}
        </p>
      )}
    </div>
  );
}

/** The offer to install the app, for a parent who went on without installing it at the first launch. */
function InstallOffer() {
  return (
    <div className={styles.setting}>
      <h3>Installation</h3>
      <p className={styles.hint}>Installe Marmotte pour l'ouvrir comme une app, sans la barre du navigateur.</p>
      {/* The prompt of the browser must be asked inside the tap: nothing is awaited before it. */}
      <button
        type="button"
        className={styles.save}
        onClick={() => {
          void promptInstall();
        }}
      >
        Installer l'app
      </button>
    </div>
  );
}

type SettingsScreenProps = {
  /** The device this runs on (the one of the browser by default). A test gives its own. */
  platform?: Platform;
  /** What the notifications of this device use of the browser (the real one by default). A test gives its own. */
  env?: PushEnv;
};

/**
 * The settings screen: the settings of the babyphone (each saved on its own), the nest (for the super admin), this device (its name, its notifications,
 * the installation when the browser offers it) and the version of the babyphone.
 */
export function SettingsScreen({ platform, env }: SettingsScreenProps) {
  const pushEnv = usePushEnv(env);
  const [device] = useState<Platform>(() => platform ?? detectCurrentPlatform());
  const { state } = useBabyphoneState();
  const [name, setName] = useState<string>(
    () => (pushEnv.storage === null ? null : getDeviceName(pushEnv.storage)) ?? defaultDeviceName(device.kind),
  );
  // The offer comes (or goes) as the browser makes it: the button follows.
  const canInstall = useCanPromptInstall();

  return (
    <div className={styles.settings}>
      <h1>Réglages</h1>
      <Section title="Babyphone">
        <BabyphoneSettings />
      </Section>
      <NetworkSettings />
      <NestSettings />
      <Section title="Cet appareil">
        <DeviceNameSetting env={pushEnv} savedName={name} onSaved={setName} />
        {canInstall && <InstallOffer />}
        <div className={styles.setting}>
          <h3>Notifications</h3>
          <NotificationsPanel platform={device} env={pushEnv} />
        </div>
      </Section>
      <Section title="Version">
        <p>{state?.version ?? "inconnue"}</p>
      </Section>
    </div>
  );
}
