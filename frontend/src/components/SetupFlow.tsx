import { useMutation, useQuery } from "@tanstack/react-query";
import { Link, useNavigate } from "@tanstack/react-router";
import { type ReactNode, useEffect, useId, useRef, useState } from "react";

import { failureText } from "../api/failureText.ts";
import { RefusalCode } from "../api/generated";
import {
  getPreferencesOptions,
  postSiesteMutation,
  postSilentMutation,
} from "../api/generated/@tanstack/react-query.gen";
import { refusalText } from "../api/refusals.ts";
import { useLiveSession } from "../live/useLiveSession.ts";
import { useBabyphoneState } from "../state/hooks.ts";
import { noteOwnModeAction } from "../state/ownActions.ts";
import { SETUP_STEPS, type SetupStep } from "../state/setupStep.ts";
import { LiveView } from "./LiveView.tsx";
import { MicTest } from "./MicTest.tsx";
import styles from "./SetupFlow.module.css";

/** The shortest countdown of the Sieste, in s (the babyphone refuses less). */
const COUNTDOWN_MIN_S = 5;

/** The longest countdown of the Sieste, in s (the babyphone refuses more). */
const COUNTDOWN_MAX_S = 300;

/** The countdown the parent typed: a whole number of seconds from 5 to 300, or `null` (empty, not whole, out of range). */
function parseCountdown(text: string): number | null {
  if (!/^\d+$/.test(text.trim())) {
    return null;
  }
  const seconds = Number(text);
  return seconds >= COUNTDOWN_MIN_S && seconds <= COUNTDOWN_MAX_S ? seconds : null;
}

/** The title of a step. After a step, the focus goes to the title of the next one: the button that was pressed is gone. */
function StepTitle({ children }: { children: string }) {
  const titleRef = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    titleRef.current?.focus();
  }, []);
  return (
    <h2 ref={titleRef} tabIndex={-1} className={styles.title}>
      {children}
    </h2>
  );
}

type FramingStepProps = {
  /** The parent goes on to the microphone test. */
  onNext: () => void;
  /** The parent skips the rest of the setup: the room has not changed since the last nap. */
  onSkip: () => void;
};

/**
 * The framing: the live, to point the camera, and its switch of the day and the night (the one of the live itself).
 *
 * This step opens its own session of the live (`useLiveSession`): it is open as long as the step is shown, and closes
 * when the parent goes on to the microphone test or leaves the setup, the step being gone then.
 */
function FramingStep({ onNext, onSkip }: FramingStepProps) {
  const live = useLiveSession(true);
  return (
    <section>
      <StepTitle>Cadrage</StepTitle>
      <p>Oriente la caméra pour bien voir le lit, puis choisis Jour ou Nuit.</p>
      <div className={styles.live}>
        <LiveView session={live} />
      </div>
      <div className={styles.actions}>
        <button type="button" className={styles.primary} onClick={onNext}>
          Suivant
        </button>
        <button type="button" className={styles.secondary} onClick={onSkip}>
          Passer
        </button>
      </div>
    </section>
  );
}

/** The microphone test. "Suivant" is always possible: a babyphone whose detection does not run can still be launched. */
function MicStep({ onNext }: { onNext: () => void }) {
  return (
    <section>
      <StepTitle>Test du micro</StepTitle>
      <MicTest />
      <div className={styles.actions}>
        <button type="button" className={styles.primary} onClick={onNext}>
          Suivant
        </button>
      </div>
    </section>
  );
}

type BlockedReasonProps = {
  /** The id the button points to (`aria-describedby`), so that a screen reader reads the reason with the button. */
  id: string;
  /** The first reason the babyphone gives for refusing the launch. */
  reason: RefusalCode;
};

/**
 * Why a launch is refused, and where the parent can put it right when there is a way: the phones (`no_recipient`,
 * `no_valid_recipient`), the microphone test (`mic_not_ok`).
 */
function BlockedReason({ id, reason }: BlockedReasonProps) {
  return (
    <p id={id} className={styles.reason}>
      {refusalText(reason)}
      {(reason === RefusalCode.NO_RECIPIENT || reason === RefusalCode.NO_VALID_RECIPIENT) && (
        <>
          {" "}
          {/* The phones screen is where a device is chosen, and where the badge of an invalid subscription is. */}
          {/* https://tanstack.com/router/latest/docs/framework/react/api/router/linkComponent */}
          <Link to="/phones">
            {reason === RefusalCode.NO_RECIPIENT ? "Choisir les téléphones" : "Voir les téléphones"}
          </Link>
        </>
      )}
      {reason === RefusalCode.MIC_NOT_OK && (
        <>
          {" "}
          {/* The step is a search parameter of `/setup`: the link carries it. */}
          {/* https://tanstack.com/router/latest/docs/framework/react/guide/navigation#search-param-links */}
          <Link to="/setup" search={{ step: "mic" }}>
            Refaire le test du micro
          </Link>
        </>
      )}
    </p>
  );
}

/** One of the two ways to launch: a title, what it does, its own controls, its button and why the button is greyed. */
function ModeOption({ title, children }: { title: string; children: ReactNode }) {
  return (
    <fieldset className={styles.option}>
      <legend>{title}</legend>
      {children}
    </fieldset>
  );
}

/**
 * The choice of the mode: "Lancer la Sieste", after a countdown that the parent can change here (from the setting
 * `countdown_s`, 5 to 300 s, or the babyphone refuses), or "Lancer la Surveillance", with no countdown. A button the
 * babyphone refuses (`sieste_blocked_by`, `silent_blocked_by` of the state) is greyed, with the text of the first reason.
 *
 * A launch that goes through is this device's own action (`noteOwnModeAction`), and the app goes to the live. Nothing is
 * written into the cache of the state: the new mode comes with the stream.
 */
function ModeStep() {
  // https://tanstack.com/router/latest/docs/framework/react/api/router/useNavigateHook
  const navigate = useNavigate();
  const { state } = useBabyphoneState();
  // The setting that prefills the field: read once here, and again after a change of the settings elsewhere.
  // https://tanstack.com/query/latest/docs/framework/react/reference/useQuery
  const preferences = useQuery(getPreferencesOptions());
  // What the parent typed, or `null` while the field shows the setting.
  const [typed, setTyped] = useState<string | null>(null);
  const countdownText = typed ?? (preferences.data === undefined ? "" : String(preferences.data.countdown_s));
  const countdown = parseCountdown(countdownText);
  // The field is empty while the settings load: that is not a mistake of the parent yet. When they could not be read, the
  // empty field is not the parent's mistake either: the hint says so, and the parent chooses the duration here.
  const countdownInvalid = countdown === null && !(typed === null && preferences.isPending);
  const settingUnreadable = typed === null && preferences.isError;

  // The launch is noted when the request is sent, not when the answer comes: the babyphone writes its new mode before it
  // answers, and the stream may bring the new state first, which must not read as a change from another device. Going
  // to the live is the business of the screen, and only done if it is still there when the answer comes.
  // https://tanstack.com/query/latest/docs/framework/react/reference/useMutation
  // https://tanstack.com/query/latest/docs/framework/react/guides/mutations
  const siesteMutation = useMutation({
    ...postSiesteMutation(),
    onMutate: () => noteOwnModeAction(Date.now()),
  });
  const silentMutation = useMutation({
    ...postSilentMutation(),
    onMutate: () => noteOwnModeAction(Date.now()),
  });
  const openLive = (): void => {
    void navigate({ to: "/live" });
  };

  const launchSieste = (): void => {
    if (countdown !== null) {
      silentMutation.reset();
      siesteMutation.mutate({ body: { countdown_s: countdown } }, { onSuccess: openLive });
    }
  };
  const launchSilent = (): void => {
    siesteMutation.reset();
    silentMutation.mutate({}, { onSuccess: openLive });
  };

  const siesteReason = state?.sieste_blocked_by[0];
  const silentReason = state?.silent_blocked_by[0];
  const pending = siesteMutation.isPending || silentMutation.isPending;
  const failure = siesteMutation.error ?? silentMutation.error;

  const countdownId = useId();
  const countdownHintId = useId();
  const siesteReasonId = useId();
  const silentReasonId = useId();

  return (
    <section>
      <StepTitle>Choix du mode</StepTitle>

      <ModeOption title="Sieste">
        <p>Le babyphone t'alerte si le bébé pleure, une fois le compte à rebours terminé.</p>
        <div className={styles.field}>
          <label htmlFor={countdownId}>Durée du compte à rebours (en secondes)</label>
          {/* The countdown in whole seconds, from 5 to 300: the babyphone refuses anything else. */}
          {/* https://developer.mozilla.org/en-US/docs/Web/HTML/Reference/Elements/input/number */}
          <input
            id={countdownId}
            type="number"
            inputMode="numeric"
            min={COUNTDOWN_MIN_S}
            max={COUNTDOWN_MAX_S}
            step={1}
            value={countdownText}
            aria-invalid={countdownInvalid && !settingUnreadable}
            aria-describedby={countdownInvalid ? countdownHintId : undefined}
            onChange={(event) => setTyped(event.target.value)}
          />
          {countdownInvalid && (
            <p id={countdownHintId} className={styles.hint}>
              {settingUnreadable
                ? "La durée réglée n'a pas pu être lue : choisis-la ici."
                : `La durée doit être un nombre entier de secondes, de ${COUNTDOWN_MIN_S} à ${COUNTDOWN_MAX_S} s.`}
            </p>
          )}
        </div>
        <button
          type="button"
          className={styles.primary}
          disabled={siesteReason !== undefined || countdown === null || pending}
          aria-describedby={siesteReason === undefined ? undefined : siesteReasonId}
          onClick={launchSieste}
        >
          Lancer la Sieste
        </button>
        {siesteReason !== undefined && <BlockedReason id={siesteReasonId} reason={siesteReason} />}
      </ModeOption>

      <ModeOption title="Surveillance">
        <p>Image et son, sans aucune alerte : pour un moment de jeu, par exemple.</p>
        <button
          type="button"
          className={styles.primary}
          disabled={silentReason !== undefined || pending}
          aria-describedby={silentReason === undefined ? undefined : silentReasonId}
          onClick={launchSilent}
        >
          Lancer la Surveillance
        </button>
        {silentReason !== undefined && <BlockedReason id={silentReasonId} reason={silentReason} />}
      </ModeOption>

      {failure !== null && (
        <p role="alert" className={styles.error}>
          {failureText(failure, "Le mode n'a pas pu être lancé. Réessaie.")}
        </p>
      )}
    </section>
  );
}

type SetupFlowProps = {
  /** The step to show: the `step` parameter of the address of `/setup`. */
  step: SetupStep;
};

/**
 * The setup, in three steps (D118): the framing of the camera (the live), the microphone test, and the choice of the
 * mode that launches the Sieste or the Surveillance. "Passer" goes straight to the choice of the mode.
 *
 * The step is in the address (`?step=`): each move adds an entry to the history, so that the back button of the phone
 * goes back one step.
 */
export function SetupFlow({ step }: SetupFlowProps) {
  // https://tanstack.com/router/latest/docs/framework/react/api/router/useNavigateHook
  // https://tanstack.com/router/latest/docs/framework/react/guide/navigation#navigate-options
  const navigate = useNavigate();
  const goTo = (next: SetupStep): void => {
    void navigate({ to: "/setup", search: { step: next } });
  };

  return (
    <div className={styles.flow}>
      <h1>Mise en place</h1>
      <p className={styles.progress}>{`Étape ${SETUP_STEPS.indexOf(step) + 1} sur ${SETUP_STEPS.length}`}</p>
      {step === "framing" && <FramingStep onNext={() => goTo("mic")} onSkip={() => goTo("mode")} />}
      {step === "mic" && <MicStep onNext={() => goTo("mode")} />}
      {step === "mode" && <ModeStep />}
    </div>
  );
}
