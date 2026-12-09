import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { StateOut } from "../api/generated";
import { getStateQueryKey } from "../api/generated/@tanstack/react-query.gen";
import { useFakeApi } from "../test/fakeApi.ts";
import { stubDocumentVisibility } from "../test/fakePage.ts";
import { type DeepPartial, makeState } from "../test/stateFixture.ts";
import { MIC_TEST_RETRY_MS } from "./micLevel.ts";
import { MicTest } from "./MicTest.tsx";

// The clock is the test's: nothing waits for real, a wait of the app (the retry, the countdown) is a `elapse`.
beforeEach(() => {
  vi.useFakeTimers();
});

afterEach(() => {
  vi.useRealTimers();
});

/** What the babyphone answers when it starts the test: 202 and the state, with the test running. */
function accepted(): Response {
  return Response.json(makeState({ mic_test: { state: "running", remaining_s: 5 } }), { status: 202 });
}

/** What the babyphone answers when it refuses (the body of the API: a sentence and a code). */
function refused(status: number, code: string): () => Response {
  return () => Response.json({ detail: `Refused: ${code}.`, code }, { status });
}

/** Lets the requests and the renders that are waiting have their turn. */
async function settle(): Promise<void> {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(0);
  });
}

/** Lets `ms` of the fake clock go by. */
async function elapse(ms: number): Promise<void> {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
}

/**
 * Renders the test of the microphone on a cache that holds a state (the setup, a working micro: `initial` changes it).
 * `answers` is what the babyphone answers to each start, in order (the last one for every start after them); `calls`
 * counts them. `setState` is the stream bringing a new state.
 */
function renderMicTest(
  options: {
    initial?: DeepPartial<StateOut>;
    answers?: Array<() => Response>;
    onResult?: (passed: boolean) => void;
  } = {},
) {
  const answers = options.answers ?? [accepted];
  const calls = { count: 0 };
  // eslint-disable-next-line react-hooks/rules-of-hooks -- test helper, not a hook
  useFakeApi({
    "POST /api/mic-test": () => {
      const answer = answers[Math.min(calls.count, answers.length - 1)]!;
      calls.count += 1;
      return answer();
    },
  });
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const state = makeState(options.initial);
  queryClient.setQueryData(getStateQueryKey(), state);
  const rendered = render(
    <QueryClientProvider client={queryClient}>
      <MicTest onResult={options.onResult} />
    </QueryClientProvider>,
  );
  // The cache tells its observers on the next turn of the clock (TanStack Query batches), which is the test's here.
  const setState = async (overrides: DeepPartial<StateOut>): Promise<void> => {
    await act(async () => {
      queryClient.setQueryData(getStateQueryKey(), makeState(overrides));
      await vi.advanceTimersByTimeAsync(0);
    });
  };
  return { queryClient, state, calls, setState, ...rendered };
}

describe("MicTest", () => {
  it("asks for a noise, then starts the test without writing the state", async () => {
    // GIVEN a babyphone that has not been tested
    const { calls, queryClient, state } = renderMicTest();

    // THEN the parent is asked to make a noise for 5 s, and can start the test
    expect(screen.getByText("Fais du bruit pendant 5 s (parle, tape dans tes mains)")).toBeInTheDocument();
    expect(screen.queryByRole("meter")).not.toBeInTheDocument();

    // WHEN the parent starts it
    fireEvent.click(screen.getByRole("button", { name: "Lancer le test" }));
    await settle();

    // THEN the babyphone is asked once, and the state of the cache is still the one of the stream (the alarm reads it
    // as the state of the last contact): the running test comes with the stream
    expect(calls.count).toBe(1);
    expect(queryClient.getQueryData(getStateQueryKey())).toBe(state);
  });

  it("shows the gauge and the countdown while running", async () => {
    // GIVEN a test that is running: 4 s left, the micro hears -30 dB
    const { setState } = renderMicTest({
      initial: { mic_test: { state: "running", remaining_s: 4 }, mic: { level_db: -30 } },
    });

    // THEN the gauge shows the level (half of its range) and the countdown the seconds left
    const gauge = screen.getByRole("meter", { name: "Niveau du micro" });
    expect(gauge).toHaveAttribute("aria-valuenow", "-30");
    expect(gauge.firstElementChild).toHaveStyle({ width: "50%" });
    expect(screen.getByRole("timer")).toHaveTextContent("Encore 4 s");
    // AND nothing to start: a test is under way
    expect(screen.queryByRole("button", { name: "Lancer le test" })).not.toBeInTheDocument();

    // WHEN the stream brings a louder level
    await setState({ mic_test: { state: "running", remaining_s: 4 }, mic: { level_db: -15 } });

    // THEN the gauge follows
    expect(screen.getByRole("meter")).toHaveAttribute("aria-valuenow", "-15");
    expect(screen.getByRole("meter").firstElementChild).toHaveStyle({ width: "75%" });

    // WHEN a second goes by
    await elapse(1_000);

    // THEN the countdown went down by itself (the babyphone sends a duration, not an instant)
    expect(screen.getByRole("timer")).toHaveTextContent("Encore 3 s");
  });

  it("shows an empty gauge when the micro gives no level", () => {
    // GIVEN a test that is running, with no level
    renderMicTest({ initial: { mic_test: { state: "running", remaining_s: 5 }, mic: { level_db: null } } });

    // THEN the gauge is empty (a meter always has a value: the bottom of its range), and says it has no level
    const gauge = screen.getByRole("meter");
    expect(gauge).toHaveAttribute("aria-valuenow", "-60");
    expect(gauge).toHaveAttribute("aria-valuetext", "pas de niveau");
    expect(gauge.firstElementChild).toHaveStyle({ width: "0%" });
  });

  it.each([
    ["passed", "Le micro t'a entendu"],
    ["failed", "Le micro n'a rien entendu"],
  ] as const)("passed and failed texts: %s", async (result, text) => {
    // GIVEN a test that is running
    const { calls, setState } = renderMicTest({ initial: { mic_test: { state: "running", remaining_s: 1 } } });

    // WHEN the stream brings its result
    await setState({ mic_test: { state: result, remaining_s: null } });

    // THEN the parent reads it, and can start again
    expect(screen.getByText(text)).toBeInTheDocument();
    expect(screen.queryByRole("meter")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Lancer le test" })).not.toBeInTheDocument();

    // WHEN the parent starts it again
    fireEvent.click(screen.getByRole("button", { name: "Refaire" }));
    await settle();

    // THEN the babyphone is asked
    expect(calls.count).toBe(1);
  });

  it("says when the test could not be judged, and lets the parent start again", async () => {
    // GIVEN a test that is running
    const { setState } = renderMicTest({ initial: { mic_test: { state: "running", remaining_s: 1 } } });

    // WHEN its window could not be judged (the detection restarted during it)
    await setState({ mic_test: { state: "unavailable", remaining_s: null } });

    // THEN the parent is told, and can start again
    expect(screen.getByText(/le test n'a pas pu être jugé/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Refaire" })).toBeInTheDocument();
  });

  it.each(["passed", "failed", "unavailable"] as const)("does not show an old result when it opens: %s", (result) => {
    // GIVEN a babyphone that keeps the result of an earlier test (made before the screen opened)
    renderMicTest({ initial: { mic_test: { state: result, remaining_s: null } } });

    // THEN the screen opens on the instruction and "Lancer le test", with no result and no "Refaire"
    expect(screen.getByText("Fais du bruit pendant 5 s (parle, tape dans tes mains)")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Lancer le test" })).toBeEnabled();
    expect(screen.queryByRole("button", { name: "Refaire" })).not.toBeInTheDocument();
    expect(screen.queryByText("Le micro t'a entendu")).not.toBeInTheDocument();
    expect(screen.queryByText("Le micro n'a rien entendu")).not.toBeInTheDocument();
    expect(screen.queryByText(/le test n'a pas pu être jugé/i)).not.toBeInTheDocument();
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });

  it("shows the result of a test it started, not the old one it opened on", async () => {
    // GIVEN a screen opened on the result of an earlier test (not shown), and a parent who starts a test
    const { calls, setState } = renderMicTest({ initial: { mic_test: { state: "failed", remaining_s: null } } });
    fireEvent.click(screen.getByRole("button", { name: "Lancer le test" }));
    await settle();
    expect(calls.count).toBe(1);

    // WHEN the stream brings the running test, then its result
    await setState({ mic_test: { state: "running", remaining_s: 4 } });
    expect(screen.getByRole("meter")).toBeInTheDocument();
    await setState({ mic_test: { state: "passed", remaining_s: null } });

    // THEN the parent reads the result of that test
    expect(screen.getByText("Le micro t'a entendu")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Refaire" })).toBeInTheDocument();
  });

  it("retries alone while the detection starts", async () => {
    // GIVEN a detection that listens for less than 30 s: the first start is refused, the second goes through
    const { calls, setState } = renderMicTest({ answers: [refused(503, "detection_starting"), accepted] });

    // WHEN the parent starts the test
    fireEvent.click(screen.getByRole("button", { name: "Lancer le test" }));
    await settle();

    // THEN it is told to wait, and cannot press the button meanwhile
    expect(screen.getByText("Le micro démarre, encore quelques secondes.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Lancer le test" })).toBeDisabled();
    expect(calls.count).toBe(1);

    // WHEN the delay is not over yet
    await elapse(MIC_TEST_RETRY_MS - 1);

    // THEN nothing is asked again
    expect(calls.count).toBe(1);

    // WHEN the delay is over
    await elapse(1);

    // THEN the test is asked again by the app alone, and the message stays up while the answer comes
    expect(calls.count).toBe(2);

    // WHEN the babyphone has accepted and the stream brings the running test
    await setState({ mic_test: { state: "running", remaining_s: 5 } });

    // THEN the gauge is there, the wait is over, and nothing more is asked
    expect(screen.getByRole("meter")).toBeInTheDocument();
    expect(screen.queryByText("Le micro démarre, encore quelques secondes.")).not.toBeInTheDocument();
    await elapse(MIC_TEST_RETRY_MS * 3);
    expect(calls.count).toBe(2);
  });

  it("keeps trying every 3 s while the detection is still starting", async () => {
    // GIVEN a detection that refuses twice, then accepts
    const { calls } = renderMicTest({
      answers: [refused(503, "detection_starting"), refused(503, "detection_starting"), accepted],
    });
    fireEvent.click(screen.getByRole("button", { name: "Lancer le test" }));
    await settle();

    // WHEN the delay goes by twice
    await elapse(MIC_TEST_RETRY_MS);
    expect(calls.count).toBe(2);
    expect(screen.getByText("Le micro démarre, encore quelques secondes.")).toBeInTheDocument();
    await elapse(MIC_TEST_RETRY_MS);

    // THEN the app asked three times in all, and stops once the babyphone accepted
    expect(calls.count).toBe(3);
    expect(screen.queryByText("Le micro démarre, encore quelques secondes.")).not.toBeInTheDocument();
    await elapse(MIC_TEST_RETRY_MS * 3);
    expect(calls.count).toBe(3);
  });

  it("stops retrying when the screen is left", async () => {
    // GIVEN a detection that is starting, and a parent who has started the test
    const { calls, unmount } = renderMicTest({ answers: [refused(503, "detection_starting"), accepted] });
    fireEvent.click(screen.getByRole("button", { name: "Lancer le test" }));
    await settle();

    // WHEN the parent leaves the screen before the retry
    unmount();
    await elapse(MIC_TEST_RETRY_MS * 3);

    // THEN no test is started that nobody is there to make a noise for
    expect(calls.count).toBe(1);
  });

  it("does not retry while the page is in the background", async () => {
    // GIVEN a detection that is starting, a parent who has started the test and then locks the phone before the retry
    const page = stubDocumentVisibility();
    const { calls } = renderMicTest({ answers: [refused(503, "detection_starting"), accepted] });
    fireEvent.click(screen.getByRole("button", { name: "Lancer le test" }));
    await settle();
    await elapse(MIC_TEST_RETRY_MS - 1);
    act(() => {
      page.hide();
    });

    // WHEN the delay goes by, and much more, with the page in the background
    await elapse(MIC_TEST_RETRY_MS * 3);

    // THEN no test is started that nobody is there for, and the wait is still on the screen
    expect(calls.count).toBe(1);
    expect(screen.getByText("Le micro démarre, encore quelques secondes.")).toBeInTheDocument();

    // WHEN the page comes back to the front
    act(() => {
      page.show();
    });

    // THEN the retry waits the whole delay again, then asks
    await elapse(MIC_TEST_RETRY_MS - 1);
    expect(calls.count).toBe(1);
    await elapse(1);
    expect(calls.count).toBe(2);
  });

  it("does not retry when another device started the test meanwhile", async () => {
    // GIVEN a detection that is starting, and a parent who has started the test
    const { calls, setState } = renderMicTest({ answers: [refused(503, "detection_starting"), accepted] });
    fireEvent.click(screen.getByRole("button", { name: "Lancer le test" }));
    await settle();

    // WHEN a test is seen running before the retry (another phone started one)
    await setState({ mic_test: { state: "running", remaining_s: 5 } });
    await elapse(MIC_TEST_RETRY_MS * 3);

    // THEN the app asks nothing more: it follows that test
    expect(calls.count).toBe(1);
    expect(screen.getByRole("meter")).toBeInTheDocument();
  });

  it("follows a test already running", async () => {
    // GIVEN a babyphone where another device just started the test, and a parent who presses the button before knowing
    const { calls, setState } = renderMicTest({ answers: [refused(409, "test_running")] });
    fireEvent.click(screen.getByRole("button", { name: "Lancer le test" }));
    await settle();

    // THEN the babyphone was asked, and the refusal is not shown as an error: the test is simply followed
    expect(calls.count).toBe(1);
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(screen.queryByText("Un test du micro est déjà en cours.")).not.toBeInTheDocument();

    // WHEN the stream brings the running test, then its result
    await setState({ mic_test: { state: "running", remaining_s: 3 }, mic: { level_db: -20 } });
    expect(screen.getByRole("meter")).toHaveAttribute("aria-valuenow", "-20");
    await setState({ mic_test: { state: "passed", remaining_s: null } });

    // THEN the parent reads the result of that test, and nothing was asked again
    expect(screen.getByText("Le micro t'a entendu")).toBeInTheDocument();
    expect(calls.count).toBe(1);
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("explains why the test cannot start when the detection does not run, and does not retry", async () => {
    // GIVEN a babyphone whose detection does not run
    const { calls } = renderMicTest({ answers: [refused(503, "detection_unavailable")] });

    // WHEN the parent starts the test
    fireEvent.click(screen.getByRole("button", { name: "Lancer le test" }));
    await settle();

    // THEN the explanation is shown, the parent can try again by hand, and the app does not
    expect(screen.getByRole("alert")).toHaveTextContent("L'écoute du micro ne tourne pas sur le babyphone.");
    expect(screen.getByRole("button", { name: "Lancer le test" })).toBeEnabled();
    await elapse(MIC_TEST_RETRY_MS * 3);
    expect(calls.count).toBe(1);
  });

  it("says so when the babyphone cannot be reached", async () => {
    // GIVEN a babyphone that does not answer
    renderMicTest({
      answers: [
        () => {
          throw new TypeError("Failed to fetch");
        },
      ],
    });

    // WHEN the parent starts the test
    fireEvent.click(screen.getByRole("button", { name: "Lancer le test" }));
    await settle();

    // THEN a message says so
    expect(screen.getByRole("alert")).toHaveTextContent("Le babyphone ne répond pas.");
  });

  it("forgets the message of a failed start when the next one goes through", async () => {
    // GIVEN a first start that is refused (the detection does not run), then one that is accepted
    renderMicTest({ answers: [refused(503, "detection_unavailable"), accepted] });
    fireEvent.click(screen.getByRole("button", { name: "Lancer le test" }));
    await settle();
    expect(screen.getByRole("alert")).toBeInTheDocument();

    // WHEN the parent tries again
    fireEvent.click(screen.getByRole("button", { name: "Lancer le test" }));
    await settle();

    // THEN the old message goes
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("tells onResult when a test ends, and only then", async () => {
    // GIVEN a screen that listens to the result, on a babyphone whose last test passed a while ago
    const onResult = vi.fn();
    const { setState } = renderMicTest({ initial: { mic_test: { state: "passed", remaining_s: null } }, onResult });

    // THEN an old result is not news
    expect(onResult).not.toHaveBeenCalled();

    // WHEN a test runs and fails
    await setState({ mic_test: { state: "running", remaining_s: 5 } });
    expect(onResult).not.toHaveBeenCalled();
    await setState({ mic_test: { state: "failed", remaining_s: null } });

    // THEN the screen is told once: not passed
    expect(onResult).toHaveBeenCalledTimes(1);
    expect(onResult).toHaveBeenLastCalledWith(false);

    // WHEN the next test passes
    await setState({ mic_test: { state: "running", remaining_s: 5 } });
    await setState({ mic_test: { state: "passed", remaining_s: null } });

    // THEN it is told again: passed
    expect(onResult).toHaveBeenCalledTimes(2);
    expect(onResult).toHaveBeenLastCalledWith(true);
  });

  it("does not tell onResult of a test that could not be judged", async () => {
    // GIVEN a screen that listens to the result, and a test that runs
    const onResult = vi.fn();
    const { setState } = renderMicTest({ initial: { mic_test: { state: "running", remaining_s: 3 } }, onResult });

    // WHEN the babyphone cannot judge it
    await setState({ mic_test: { state: "unavailable", remaining_s: null } });

    // THEN there is no verdict to tell
    expect(onResult).not.toHaveBeenCalled();
  });
});
