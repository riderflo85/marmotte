import { useMutation } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";

import { ApiRefusal } from "../api/client.ts";
import { failureText } from "../api/failureText.ts";
import { MicTestState, RefusalCode } from "../api/generated";
import { postMicTestMutation } from "../api/generated/@tanstack/react-query.gen";
import { refusalText } from "../api/refusals.ts";
import { usePageVisible } from "../connection/hooks.ts";
import { remainingSeconds } from "../state/babyphone.ts";
import { useBabyphoneState, useNow } from "../state/hooks.ts";
import { GAUGE_MAX_DB, GAUGE_MIN_DB, levelPercent, MIC_TEST_RETRY_MS } from "./micLevel.ts";
import styles from "./MicTest.module.css";

/** What the screen says under the button: the detection is starting (the app asks again alone), or why it failed. */
type Notice = { kind: "starting" } | { kind: "error"; text: string };

/**
 * What a failed start of the test shows. A test that already runs (`test_running`) is no failure: the screen follows
 * it, so it shows nothing.
 */
function noticeOf(error: unknown): Notice | null {
  if (error instanceof ApiRefusal) {
    if (error.code === RefusalCode.DETECTION_STARTING) {
      return { kind: "starting" };
    }
    if (error.code === RefusalCode.TEST_RUNNING) {
      return null;
    }
  }
  return { kind: "error", text: failureText(error, "Le test n'a pas pu être lancé. Réessaie.") };
}

type MicTestProps = {
  /** Called once when a test that was running ends with a verdict: `true` when the micro heard the parent. */
  onResult?: (passed: boolean) => void;
};

/**
 * The test of the microphone with a noise made by the parent (F-58), for the setup and for the state screen: "Fais du
 * bruit pendant 5 s (parle, tape dans tes mains)", then "Lancer le test". The test is the babyphone's: it runs for 5 s,
 * and the screen follows `mic_test` and `mic.level_db` of the state of the stream (a gauge and a countdown while it
 * runs, then "Le micro t'a entendu" or "Le micro n'a rien entendu", and "Refaire"). So it follows a test that another
 * device started.
 *
 * A result is shown only for a test this screen followed from its running: one it started, or one that was already
 * running when it opened. The result the babyphone keeps from an earlier test (an hour ago, before the screen opened) is
 * not shown: the screen opens on the instruction and "Lancer le test".
 *
 * Starting the test (`POST /api/mic-test`) writes nothing into the cache of the state: the running test arrives with
 * the stream, like every change.
 *
 * While the detection listens for less than 30 s the babyphone refuses (`detection_starting`): the screen says so and
 * asks again alone every `MIC_TEST_RETRY_MS`, until the babyphone accepts or something else comes up. A parent who
 * leaves the screen, or whose page goes to the background (a locked phone), stops it: a test started with nobody to
 * make a noise would fail, and put the micro out of order.
 */
export function MicTest({ onResult }: MicTestProps) {
  const { state, receivedAt } = useBabyphoneState();
  const now = useNow();
  const testState = state?.mic_test.state ?? MicTestState.IDLE;
  const running = testState === MicTestState.RUNNING;
  const [notice, setNotice] = useState<Notice | null>(null);

  // https://tanstack.com/query/latest/docs/framework/react/reference/useMutation
  // https://tanstack.com/query/latest/docs/framework/react/guides/mutations
  const mutation = useMutation({
    ...postMicTestMutation(),
    // A try that goes on from a wait keeps it on the screen (the retry is the app's own); any other starts clean.
    onMutate: () => setNotice((current) => (current?.kind === "starting" ? current : null)),
    onSuccess: () => setNotice(null),
    onError: (error) => setNotice(noticeOf(error)),
  });
  const { mutate } = mutation;
  // The page is in front or not: a phone that was locked while the detection started must not get a test nobody is there for.
  const visible = usePageVisible();

  // A test that runs is what the screen is about: what was said about a start before is over (and so is the retry).
  // State adjusted while rendering, as the docs do for what follows a change of the data.
  // https://react.dev/learn/you-might-not-need-an-effect#adjusting-some-state-when-a-prop-changes
  const [wasRunning, setWasRunning] = useState(running);
  if (running !== wasRunning) {
    setWasRunning(running);
    if (running) {
      setNotice(null);
    }
  }

  // Whether this screen has seen a test run: only then is the result the state keeps (`passed`, `failed`, `unavailable`)
  // the result of a test it followed, and not an old one. It stays so for the life of the screen.
  const [followed, setFollowed] = useState(running);
  if (running && !followed) {
    setFollowed(true);
  }
  const shown = followed ? testState : MicTestState.IDLE;

  // The retry: after each refusal of the detection that starts, a timer asks again. A new refusal is a new notice, so the
  // effect runs again; leaving the screen, a page that goes to the background (a locked phone) or a test seen running
  // clears the timer. A page that comes back to the front waits the whole delay again.
  // https://react.dev/reference/react/useEffect
  // https://developer.mozilla.org/en-US/docs/Web/API/Window/setTimeout
  useEffect(() => {
    if (notice?.kind !== "starting" || !visible) {
      return;
    }
    const timer = setTimeout(() => mutate({}), MIC_TEST_RETRY_MS);
    return () => clearTimeout(timer);
  }, [notice, visible, mutate]);

  // A test that was running and ends with a verdict is news for the screen that listens; a result that was already
  // there when the screen opened is not. `unavailable` is no verdict.
  const previousTestState = useRef(testState);
  useEffect(() => {
    const before = previousTestState.current;
    previousTestState.current = testState;
    if (before === MicTestState.RUNNING && (testState === MicTestState.PASSED || testState === MicTestState.FAILED)) {
      onResult?.(testState === MicTestState.PASSED);
    }
  }, [testState, onResult]);

  if (running) {
    const level = state?.mic.level_db ?? null;
    const seconds = state === undefined ? null : remainingSeconds(state.mic_test.remaining_s, receivedAt, now);
    return (
      <div className={styles.micTest}>
        <p>Fais du bruit : parle, tape dans tes mains…</p>
        {/* The level of the sound the micro hears, from -60 dB (empty) to 0 dB (full). */}
        {/* https://developer.mozilla.org/en-US/docs/Web/Accessibility/ARIA/Reference/Roles/meter_role */}
        <div
          role="meter"
          aria-label="Niveau du micro"
          aria-valuemin={GAUGE_MIN_DB}
          aria-valuemax={GAUGE_MAX_DB}
          aria-valuenow={level ?? GAUGE_MIN_DB}
          aria-valuetext={level === null ? "pas de niveau" : `${Math.round(level)} dB`}
          className={styles.gauge}
        >
          <div className={styles.level} style={{ width: `${levelPercent(level)}%` }} />
        </div>
        {/* https://developer.mozilla.org/en-US/docs/Web/Accessibility/ARIA/Reference/Roles/timer_role */}
        {seconds !== null && <p role="timer">{`Encore ${seconds} s`}</p>}
      </div>
    );
  }

  // The button waits for the answer of a start, and for the retry that is on its way.
  const busy = mutation.isPending || notice?.kind === "starting";
  return (
    <div className={styles.micTest}>
      {shown === MicTestState.IDLE && <p>Fais du bruit pendant 5 s (parle, tape dans tes mains)</p>}
      {shown === MicTestState.PASSED && (
        <p role="status" className={styles.passed}>
          <span aria-hidden="true">✓ </span>Le micro t'a entendu
        </p>
      )}
      {shown === MicTestState.FAILED && (
        <p role="status" className={styles.failed}>
          <span aria-hidden="true">✗ </span>Le micro n'a rien entendu
        </p>
      )}
      {shown === MicTestState.UNAVAILABLE && (
        <p role="status">Le test n'a pas pu être jugé : l'écoute du micro s'est interrompue. Refais-le.</p>
      )}
      {notice?.kind === "starting" && (
        <p role="status" className={styles.wait}>
          {refusalText(RefusalCode.DETECTION_STARTING)}
        </p>
      )}
      {notice?.kind === "error" && (
        <p role="alert" className={styles.error}>
          {notice.text}
        </p>
      )}
      <button type="button" className={styles.start} disabled={busy} onClick={() => mutate({})}>
        {shown === MicTestState.IDLE ? "Lancer le test" : "Refaire"}
      </button>
    </div>
  );
}
