import { useMutation } from "@tanstack/react-query";
import { Link, useNavigate } from "@tanstack/react-router";
import { useId, useState } from "react";

import { failureText } from "../api/failureText.ts";
import {
  CameraStatus,
  ComponentStatus,
  MicStatus,
  Mode,
  RefusalCode,
  Service,
  type StateOut,
  WatchedPart,
  WifiBand,
} from "../api/generated";
import {
  postAcceptCameraFailureMutation,
  postEndMutation,
  postSiesteMutation,
  postSilentMutation,
} from "../api/generated/@tanstack/react-query.gen";
import { refusalText } from "../api/refusals.ts";
import { useAlarm, useBabyphoneSilent } from "../connection/hooks.ts";
import { timeOfAge } from "../state/climate.ts";
import { alertsGoOn, type FailureWarning, failureWarnings, isMicFailed } from "../state/failures.ts";
import { formatDuration, hasValidRecipient, isInService, modeTitle, remainingSeconds } from "../state/babyphone.ts";
import { useBabyphoneState, useNow, useStreamSnapshot } from "../state/hooks.ts";
import { noteOwnModeAction } from "../state/ownActions.ts";
import { isOldState, isReconnecting } from "../state/stateStream.ts";
import { certificateText } from "./certificateText.ts";
import { ClimateLine } from "./ClimateLine.tsx";
import { ConfirmDialog } from "./ConfirmDialog.tsx";
import { MicTest } from "./MicTest.tsx";
import { RebootButton } from "./RebootButton.tsx";
import styles from "./StatusScreen.module.css";
import { useMediaQuery, WIDE_QUERY } from "./useMediaQuery.ts";

/** How a part of the babyphone is doing, for the colour of its indicator. */
type Level = "good" | "bad" | "unknown";

/** What an indicator says: a mark, a word and a level (provisional texts: lot 12). */
type Indicator = { text: string; level: Level };

function micIndicator(status: MicStatus): Indicator {
  switch (status) {
    case MicStatus.OK:
      return { text: "ok", level: "good" };
    case MicStatus.SILENT:
    case MicStatus.TEST_FAILED:
      return { text: "en panne", level: "bad" };
    case MicStatus.UNKNOWN:
      return { text: "inconnu", level: "unknown" };
    default: {
      const unknownStatus: never = status;
      return unknownStatus;
    }
  }
}

function cameraIndicator(status: CameraStatus): Indicator {
  switch (status) {
    case CameraStatus.OK:
      return { text: "ok", level: "good" };
    case CameraStatus.FAILED:
      return { text: "en panne", level: "bad" };
    // A camera on demand that sleeps (F-31): not a failure.
    case CameraStatus.STANDBY:
      return { text: "en veille", level: "good" };
    case CameraStatus.UNKNOWN:
      return { text: "inconnue", level: "unknown" };
    default: {
      const unknownStatus: never = status;
      return unknownStatus;
    }
  }
}

function networkIndicator({ status, internet_lost }: StateOut["network"]): Indicator {
  switch (status) {
    case ComponentStatus.OK:
      // A working link with no way out is not « ok »: the warning under it says that no alert can leave.
      return internet_lost ? { text: "sans internet", level: "bad" } : { text: "ok", level: "good" };
    case ComponentStatus.FAILED:
      return { text: "en panne", level: "bad" };
    case ComponentStatus.UNKNOWN:
      return { text: "inconnu", level: "unknown" };
    default: {
      const unknownStatus: never = status;
      return unknownStatus;
    }
  }
}

/** The detection (« IA »): `unknown` while the babyphone starts. */
function detectionIndicator(status: ComponentStatus): Indicator {
  switch (status) {
    case ComponentStatus.OK:
      return { text: "active", level: "good" };
    case ComponentStatus.FAILED:
      return { text: "arrêtée", level: "bad" };
    case ComponentStatus.UNKNOWN:
      return { text: "inconnue", level: "unknown" };
    default: {
      const unknownStatus: never = status;
      return unknownStatus;
    }
  }
}

/** What was repaired last; nothing for the micro, which the babyphone never gives. */
function repairedText(part: WatchedPart, time: string): string | null {
  switch (part) {
    case WatchedPart.DETECTION:
      return `Détection relancée à ${time}`;
    case WatchedPart.SENDING:
      return `Notifications relancées à ${time}`;
    case WatchedPart.CAMERA:
      return `Caméra relancée à ${time}`;
    case WatchedPart.MIC:
      return null;
    default: {
      const unknownPart: never = part;
      return unknownPart;
    }
  }
}

/** Whether that part is failed now: its last repair is then old news. */
function isPartFailed(state: StateOut, part: WatchedPart): boolean {
  switch (part) {
    case WatchedPart.DETECTION:
      return state.detection.status === ComponentStatus.FAILED;
    case WatchedPart.SENDING:
      return state.sending.status === ComponentStatus.FAILED;
    case WatchedPart.CAMERA:
      return state.camera.status === CameraStatus.FAILED;
    case WatchedPart.MIC:
      return isMicFailed(state.mic.status);
    default: {
      const unknownPart: never = part;
      return unknownPart;
    }
  }
}

/** The mark before the word of an indicator: it repeats the level for those who do not see the colour. */
const LEVEL_MARKS: Record<Level, string> = { good: "✓", bad: "⚠", unknown: "?" };

/** One line of the indicators: the part, and how it is doing. */
function IndicatorItem({ label, indicator, detail }: { label: string; indicator: Indicator; detail?: string }) {
  return (
    <li className={styles.indicator} data-level={indicator.level}>
      <span aria-hidden="true">{LEVEL_MARKS[indicator.level]} </span>
      {`${label} : ${indicator.text}`}
      {detail !== undefined && <span className={styles.detail}>{detail}</span>}
    </li>
  );
}

/** The title and the detail of a warning. */
function WarningText({ warning }: { warning: FailureWarning }) {
  return (
    <>
      <p className={styles.warningTitle}>{warning.title}</p>
      <p className={styles.warningDetail}>{warning.detail}</p>
    </>
  );
}

/** The name of the section of each warning, but the micro's (`MicSection`). */
const SECTION_NAMES: Record<Exclude<FailureWarning["id"], "mic">, string> = {
  detection: "Détection",
  internet: "Internet",
  sending: "Envoi des notifications",
};

/**
 * The micro that is out of order (F-59) or often stops: what it costs the alerts, and the parent can do the test again
 * in place (the component of the setup). The test stays on the screen until the parent closes it, so that "Le micro t'a
 * entendu" is read even when the micro is back and the warning is gone.
 */
function MicSection({ warning }: { warning: FailureWarning | undefined }) {
  const [testOpen, setTestOpen] = useState(false);
  if (warning === undefined && !testOpen) {
    return null;
  }
  return (
    <section className={styles.warning} aria-label="Micro">
      {warning !== undefined && <WarningText warning={warning} />}
      {testOpen ? (
        <>
          <MicTest />
          <button type="button" className={styles.secondary} onClick={() => setTestOpen(false)}>
            Fermer le test
          </button>
        </>
      ) : (
        <button type="button" className={styles.secondary} onClick={() => setTestOpen(true)}>
          Refaire le test
        </button>
      )}
    </section>
  );
}

/**
 * The camera that is out of order and that the parents did not accept yet (F-60): a warning, and "J'ai compris". The
 * babyphone keeps the acceptance, and the stream brings it back: nothing is written into the cache of the state here.
 * Once accepted, the failure is only the small indicator of the camera.
 */
function CameraSection({ goOn }: { goOn: boolean }) {
  // https://tanstack.com/query/latest/docs/framework/react/reference/useMutation
  // https://tanstack.com/query/latest/docs/framework/react/guides/mutations
  const accept = useMutation(postAcceptCameraFailureMutation());
  return (
    <section className={styles.warning} aria-label="Caméra">
      <p className={styles.warningTitle}>Caméra en panne</p>
      {goOn && <p className={styles.warningDetail}>Les alertes continuent.</p>}
      {accept.isError && (
        <p role="alert" className={styles.error}>
          {failureText(accept.error, "La panne n'a pas pu être acceptée. Réessaie.")}
        </p>
      )}
      <button type="button" className={styles.secondary} disabled={accept.isPending} onClick={() => accept.mutate({})}>
        J'ai compris
      </button>
    </section>
  );
}

/** The alert that nobody could be warned (F-37): big, with the way to the devices. */
function NoRecipientAlert() {
  return (
    <section className={styles.bigAlert} aria-label="Destinataires">
      <p className={styles.bigAlertTitle}>Aucun appareil ne recevra les alertes</p>
      {/* The devices screen is where a device is chosen, and where the badge of an invalid subscription is. */}
      {/* https://tanstack.com/router/latest/docs/framework/react/api/router/linkComponent */}
      <Link to="/phones" className={styles.bigAlertLink}>
        Voir les appareils
      </Link>
    </section>
  );
}

/**
 * The certificate that should have been renewed already: the address of the babyphone will stop opening in `days` days.
 * A warning, not the loud alert of the missing recipient: the live and the alerts still work today.
 */
function CertificateAlert({ days }: { days: number }) {
  return (
    <section className={styles.warning} aria-label="Certificat">
      <p className={styles.warningTitle}>{certificateText(days)}</p>
    </section>
  );
}

/** The chip of the babyphone is so hot that it slows down. */
function HotAlert({ temperatureC }: { temperatureC: number }) {
  return (
    <section className={styles.warning} aria-label="Babyphone">
      <p className={styles.warningTitle}>Le babyphone chauffe trop</p>
      <p className={styles.warningDetail}>
        {`${temperatureC}\u00a0°C : il ralentit. Dégage ses aérations et éloigne-le de toute source de chaleur.`}
      </p>
    </section>
  );
}

/** A button that the babyphone refuses is greyed, and its reason is written under it and read with it. */
function ActionButton(props: { label: string; reason: RefusalCode | undefined; busy: boolean; onPress: () => void }) {
  const reasonId = useId();
  return (
    <div className={styles.action}>
      <button
        type="button"
        className={styles.primary}
        disabled={props.reason !== undefined || props.busy}
        aria-describedby={props.reason === undefined ? undefined : reasonId}
        onClick={props.onPress}
      >
        {props.label}
      </button>
      {props.reason !== undefined && (
        <p id={reasonId} className={styles.reason}>
          {refusalText(props.reason)}
        </p>
      )}
    </div>
  );
}

/**
 * What the parent can do, by what the babyphone is doing:
 * - out of service: see the live, go to the setup;
 * - in the sieste (the countdown included): the live, the surveillance, the end;
 * - in the surveillance: the live, the sieste, the end.
 *
 * The end asks first (`ConfirmDialog`). A launch goes to the live, the end to the state (D113: the screen changes only
 * after an action of this device). Each action notes itself as this device's own when the request is sent
 * (`noteOwnModeAction`): the change of the mode that follows must not be announced as coming from another parent. The
 * babyphone's answer is not written into the cache of the state either: the new mode arrives by the stream, like every
 * change.
 */
function Actions({ state, showLiveLink }: { state: StateOut; showLiveLink: boolean }) {
  // https://tanstack.com/router/latest/docs/framework/react/api/router/useNavigateHook
  const navigate = useNavigate();
  // The service that the window asks about ending, or `null` when no window is open.
  const [confirming, setConfirming] = useState<Service | null>(null);
  const alarmRinging = useAlarm().ringing;
  if (confirming !== null && (state.service !== confirming || alarmRinging)) {
    // The service ended or changed elsewhere while the window was open: its question is no longer the one to answer,
    // and the parent must not confirm the end of something else. The alarm rings: a modal window makes the rest of the
    // page inert, the alarm with it, and the alarm must be stopped first (nothing is sent; the parent asks again after).
    // State adjusted while rendering, as the docs do for what follows a change of the data.
    // https://react.dev/learn/you-might-not-need-an-effect#adjusting-some-state-when-a-prop-changes
    setConfirming(null);
  }

  // https://tanstack.com/query/latest/docs/framework/react/reference/useMutation
  // https://tanstack.com/query/latest/docs/framework/react/guides/mutations
  const endMutation = useMutation({ ...postEndMutation(), onMutate: () => noteOwnModeAction(Date.now()) });
  const siesteMutation = useMutation({ ...postSiesteMutation(), onMutate: () => noteOwnModeAction(Date.now()) });
  const silentMutation = useMutation({ ...postSilentMutation(), onMutate: () => noteOwnModeAction(Date.now()) });
  const mutations = [endMutation, siesteMutation, silentMutation];
  const busy = mutations.some((mutation) => mutation.isPending);
  const failure = mutations.find((mutation) => mutation.isError)?.error;
  // A new action starts clean: the failure of the previous one is over.
  const resetOthers = (except: (typeof mutations)[number]): void => {
    for (const mutation of mutations) {
      if (mutation !== except) {
        mutation.reset();
      }
    }
  };

  // Only what is still on the screen when the answer comes moves the app: the parent may have gone elsewhere.
  const goTo = (to: "/" | "/live") => (): void => {
    void navigate({ to });
  };

  const launchSieste = (): void => {
    resetOthers(siesteMutation);
    // No countdown: the babyphone takes the one the parents set.
    siesteMutation.mutate({ body: {} }, { onSuccess: goTo("/live") });
  };
  const launchSilent = (): void => {
    resetOthers(silentMutation);
    silentMutation.mutate({}, { onSuccess: goTo("/live") });
  };
  const end = (): void => {
    setConfirming(null);
    resetOthers(endMutation);
    endMutation.mutate({}, { onSuccess: goTo("/") });
  };

  const inService = isInService(state);
  const isSieste = state.service === Service.SIESTE;
  const endLabel = isSieste ? "Terminer la sieste" : "Terminer la surveillance";

  return (
    <div className={styles.actions}>
      {/* The live and the setup are screens of their own: links (the setup opens on its first step). The live link */}
      {/* is not for a wide screen, whose live pane has its own button. */}
      {/* https://tanstack.com/router/latest/docs/framework/react/api/router/linkComponent */}
      {showLiveLink && (
        <Link to="/live" className={styles.primaryLink}>
          Voir le live
        </Link>
      )}
      {!inService && (
        <Link to="/setup" search={{ step: "framing" }} className={styles.primaryLink}>
          Mise en place
        </Link>
      )}
      {state.service === Service.SIESTE && (
        <ActionButton
          label="Lancer la Surveillance"
          reason={state.silent_blocked_by[0]}
          busy={busy}
          onPress={launchSilent}
        />
      )}
      {state.service === Service.SILENT && (
        <ActionButton label="Lancer la Sieste" reason={state.sieste_blocked_by[0]} busy={busy} onPress={launchSieste} />
      )}
      {inService && (
        <ActionButton
          label={endLabel}
          reason={state.mode === Mode.MAINTENANCE ? RefusalCode.MAINTENANCE : undefined}
          busy={busy}
          onPress={() => setConfirming(state.service)}
        />
      )}
      {failure !== undefined && failure !== null && (
        <p role="alert" className={styles.error}>
          {failureText(failure, "L'action n'a pas pu être faite. Réessaie.")}
        </p>
      )}
      {confirming !== null && (
        <ConfirmDialog
          title={`${endLabel} ?`}
          message={isSieste ? "Plus aucune alerte ne partira." : undefined}
          confirmLabel="Terminer"
          onConfirm={end}
          onCancel={() => setConfirming(null)}
        />
      )}
    </div>
  );
}

/** The age of the last news of the babyphone, for the screen: « il y a 45 s ». */
function ageText(lastMessageAt: number, now: number): string {
  return `il y a ${formatDuration(Math.max(0, Math.floor((now - lastMessageAt) / 1000)))}`;
}

/**
 * The state screen, the home of the app (and the second pane of a wide screen on `/live`): the mode in large, with the
 * countdowns that the app counts down itself between two messages, the indicators of the micro, the detection, the
 * camera and the network, the climate of the room, what is wrong (nobody to warn, every failure with the restart that
 * may repair it, camera, too hot), and what the parent can do.
 *
 * When the stream is silent, the state stays, greyed, with the age of the last news; the message of the cut is the one
 * of the banners (`Banners`). While the app waits again for a message (it came back to the front), the state is greyed
 * and dated the same way, with "Reconnexion…" until the first message. With no state at all (nothing came yet, or the
 * first read failed) the screen says so instead of staying blank.
 */
export function StatusScreen() {
  const { state, receivedAt } = useBabyphoneState();
  const now = useNow();
  const stream = useStreamSnapshot();
  const { lastMessageAt } = stream;
  const unreachable = useBabyphoneSilent();
  // A wide screen has its live pane, with its own "Voir le live": the state does not offer it a second time.
  const wide = useMediaQuery(WIDE_QUERY);

  if (state === undefined) {
    return (
      <div className={styles.status}>
        {/* The title of the screen, for the screen readers: the mode is the big text under it. */}
        <h1 className={styles.visuallyHidden}>État</h1>
        <p role="status" className={styles.unknown}>
          {unreachable ? "L'état du babyphone n'est pas connu." : "Connexion au babyphone…"}
        </p>
      </div>
    );
  }

  // Silent, or waiting again for a message after the app came back to the front: the state is the one of the last
  // message, not a fresh one.
  const stale = isOldState(stream);
  const title = modeTitle(
    state,
    remainingSeconds(state.countdown_remaining_s, receivedAt, now),
    remainingSeconds(state.startup_remaining_s, receivedAt, now),
  );
  const { last_image_age_s: imageAgeS } = state.camera;
  const lastImage =
    imageAgeS === null
      ? undefined
      : `Dernière image il y a ${formatDuration(Math.floor(imageAgeS + Math.max(0, now - receivedAt) / 1000))}`;
  const repaired =
    state.last_repaired === null || isPartFailed(state, state.last_repaired.part)
      ? null
      : repairedText(state.last_repaired.part, timeOfAge(receivedAt, state.last_repaired.age_s));
  const { temperature_c: boardC, hot } = state.board;
  const cameraFailedUnaccepted = state.camera.status === CameraStatus.FAILED && !state.camera.failure_accepted;
  const warnings = failureWarnings(state);

  return (
    <div className={styles.status}>
      <h1 className={styles.visuallyHidden}>État</h1>
      {/* No live region: the age ticks every second, and the cut itself is announced by the banners. */}
      {stale && lastMessageAt !== null && (
        <p className={styles.age}>{`Dernière nouvelle ${ageText(lastMessageAt, now)}`}</p>
      )}
      {/* Said once, not ticking: a status for the screen readers. Until the first message of the new connection. */}
      {isReconnecting(stream) && (
        <p role="status" className={styles.age}>
          Reconnexion…
        </p>
      )}
      <section aria-label="État du babyphone" className={styles.state} data-stale={stale}>
        <h2 className={styles.mode}>{title}</h2>
        <ul className={styles.indicators} aria-label="Indicateurs du babyphone">
          <IndicatorItem label="Micro" indicator={micIndicator(state.mic.status)} />
          <IndicatorItem label="IA" indicator={detectionIndicator(state.detection.status)} />
          <IndicatorItem label="Caméra" indicator={cameraIndicator(state.camera.status)} detail={lastImage} />
          <IndicatorItem label="Réseau" indicator={networkIndicator(state.network)} />
        </ul>
        {state.network.link === "wifi" && state.network.band === WifiBand["2_4"] && (
          <p className={styles.note}>Wi-Fi en 2,4 GHz : l'image peut se figer.</p>
        )}
        <ClimateLine climate={state.climate} receivedAt={receivedAt} />
        {repaired !== null && <p className={styles.quiet}>{repaired}</p>}
        {!state.clock_synced && <p className={styles.note}>Le babyphone n'est pas encore à l'heure</p>}
        {!hasValidRecipient(state) && <NoRecipientAlert />}
        {state.certificate.renewal_late && state.certificate.expires_in_days !== null && (
          <CertificateAlert days={state.certificate.expires_in_days} />
        )}
        <MicSection warning={warnings.find((warning) => warning.id === "mic")} />
        {warnings.map(
          (warning) =>
            warning.id !== "mic" && (
              <section key={warning.id} className={styles.warning} aria-label={SECTION_NAMES[warning.id]}>
                <WarningText warning={warning} />
              </section>
            ),
        )}
        {cameraFailedUnaccepted && <CameraSection goOn={!stale && alertsGoOn(state)} />}
        {hot && boardC !== null && <HotAlert temperatureC={boardC} />}
        <RebootButton />
        <Actions state={state} showLiveLink={!wide} />
        {!hot && boardC !== null && <p className={styles.quiet}>{`Babyphone : ${boardC}\u00a0°C`}</p>}
      </section>
    </div>
  );
}
