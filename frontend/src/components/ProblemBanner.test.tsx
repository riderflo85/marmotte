import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, onTestFinished, vi } from "vitest";

import { getStateQueryKey } from "../api/generated/@tanstack/react-query.gen";
import type { StateOut } from "../api/generated";
import { DURABLE_CUT_MS, type LiveTrouble, steadyNow } from "../connection/diagnosis.ts";
import { LiveSession } from "../live/session.ts";
import { useFakeApi } from "../test/fakeApi.ts";
import { fakeWebRtc } from "../test/fakeWebRtc.ts";
import { streamIs } from "../test/stream.ts";
import { type DeepPartial, makePhone, makeState } from "../test/stateFixture.ts";
import { ProblemBanner } from "./ProblemBanner.tsx";

const NOW = new Date("2026-12-09T10:00:00Z");

/** Renders the banner on a cache that holds a state (the babyphone answers), or none and a read that fails. */
function renderBanner(
  props: { liveTrouble: LiveTrouble; troubleSince: number | null },
  state: "none" | DeepPartial<StateOut> = {},
): void {
  // eslint-disable-next-line react-hooks/rules-of-hooks -- test helper, not a hook
  useFakeApi(state === "none" ? { "GET /api/state": { status: 500 } } : {});
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  if (state !== "none") {
    queryClient.setQueryData(
      getStateQueryKey(),
      makeState({ mode: "sieste", service: "sieste", recipients: [makePhone()], ...state }),
    );
  }
  render(
    <QueryClientProvider client={queryClient}>
      <ProblemBanner {...props} />
    </QueryClientProvider>,
  );
}

/** Makes `navigator.onLine` say what the test wants. */
function setOnLine(value: boolean): void {
  vi.spyOn(navigator, "onLine", "get").mockReturnValue(value);
}

describe("ProblemBanner", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.setSystemTime(NOW);
  });

  afterEach(() => {
    vi.restoreAllMocks();
    vi.useRealTimers();
  });

  it("shows nothing when nothing is wrong", () => {
    // GIVEN a live with no trouble, a device on the network and a babyphone that answers
    renderBanner({ liveTrouble: "none", troubleSince: null });

    // THEN there is no banner
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("says the live is broken on the babyphone", () => {
    // GIVEN a live that does not come, the babyphone answering
    renderBanner({ liveTrouble: "broken", troubleSince: steadyNow() });

    // THEN the banner says so, and that the alerts go on
    expect(screen.getByRole("status")).toHaveTextContent("Le live est en panne sur le babyphone, nouvel essai…");
    expect(screen.getByRole("status")).toHaveTextContent("Les alertes continuent.");
  });

  it.each(["broken", "frozen"] as const)("does not say that the alerts go on when they are cut: %s", (trouble) => {
    // GIVEN a failed detection, and a live cut for 2 min
    renderBanner(
      { liveTrouble: trouble, troubleSince: steadyNow() - DURABLE_CUT_MS },
      { detection: { status: "failed" } },
    );

    // THEN
    expect(screen.getByRole("alert")).toHaveTextContent("Le live ne revient pas.");
    expect(screen.queryByText("Les alertes continuent.")).not.toBeInTheDocument();
  });

  it.each<[string, DeepPartial<StateOut>]>([
    ["starting", { mode: "starting" }],
    ["setup", { mode: "setup", service: "none" }],
    ["countdown", { mode: "countdown" }],
    ["silent", { mode: "silent", service: "silent" }],
    ["maintenance", { mode: "maintenance" }],
    ["no recipient", { recipients: [] }],
    ["an invalid subscription", { recipients: [makePhone({ subscription_valid: false })] }],
  ])("does not say that the alerts go on: %s", (_case, overrides) => {
    // GIVEN no alert that could leave
    renderBanner({ liveTrouble: "broken", troubleSince: steadyNow() }, overrides);

    // THEN
    expect(screen.getByRole("status")).toHaveTextContent("Le live est en panne");
    expect(screen.queryByText("Les alertes continuent.")).not.toBeInTheDocument();
  });

  it("does not say that the alerts go on while the state may be an old one", () => {
    // GIVEN the app waiting again for a message
    streamIs({ status: "connecting", lastMessageAt: Date.now(), reachedSinceOpening: true });

    // WHEN
    renderBanner({ liveTrouble: "broken", troubleSince: steadyNow() });

    // THEN
    expect(screen.getByRole("status")).toHaveTextContent("Le live est en panne");
    expect(screen.queryByText("Les alertes continuent.")).not.toBeInTheDocument();
  });

  it("does not say that the alerts go on before any state", () => {
    // GIVEN no state at all, the read not answered yet
    renderBanner({ liveTrouble: "broken", troubleSince: steadyNow() }, "none");

    // THEN
    expect(screen.getByRole("status")).toHaveTextContent("Le live est en panne");
    expect(screen.queryByText("Les alertes continuent.")).not.toBeInTheDocument();
  });

  it("says the image is frozen", () => {
    // GIVEN an image that stopped
    renderBanner({ liveTrouble: "frozen", troubleSince: steadyNow() });

    // THEN the banner says so
    expect(screen.getByRole("status")).toHaveTextContent("Image figée, reconnexion…");
  });

  it("puts the device before the live: no network", () => {
    // GIVEN a device without a network and a live that does not come
    setOnLine(false);
    renderBanner({ liveTrouble: "broken", troubleSince: steadyNow() });

    // THEN the banner names the device, not the live
    expect(screen.getByRole("status")).toHaveTextContent("Cet appareil n'a plus de réseau.");
    expect(screen.queryByText(/Le live est en panne/)).not.toBeInTheDocument();
  });

  it("puts the babyphone before the live: it was never reached and its state cannot be read", async () => {
    // GIVEN a babyphone that never answered since the app opened, and a live that does not come
    renderBanner({ liveTrouble: "broken", troubleSince: steadyNow() }, "none");

    // THEN, once the read of the state has failed, the banner names the babyphone
    await act(async () => {
      await vi.advanceTimersByTimeAsync(0);
    });
    expect(screen.getByRole("status")).toHaveTextContent("Le babyphone ne répond pas.");
  });

  it("warns strongly when the live has not come back for 2 min", () => {
    // GIVEN a live that does not come, since just under 2 min
    renderBanner({ liveTrouble: "broken", troubleSince: steadyNow() - DURABLE_CUT_MS + 1_000 });
    expect(screen.getByRole("status")).toHaveTextContent("Le live est en panne");
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();

    // WHEN 2 min have gone by
    act(() => {
      vi.advanceTimersByTime(1_000);
    });

    // THEN the warning is strong, and says the alerts go on
    expect(screen.getByRole("alert")).toHaveTextContent("Le live ne revient pas.");
    expect(screen.getByRole("alert")).toHaveTextContent("Les alertes continuent.");
    expect(screen.queryByText(/nouvel essai/)).not.toBeInTheDocument();
  });

  it("a clock set back during the cut does not delay the strong warning", async () => {
    // GIVEN a real session, on the clock of the app, whose offer the babyphone refuses
    vi.spyOn(console, "warn").mockImplementation(() => {});
    const { createPeerConnection, createStream } = fakeWebRtc();
    const postOffer = (): Promise<never> => Promise.reject(new Error("The live is down."));
    const session = new LiveSession({ createPeerConnection, createStream, postOffer });
    onTestFinished(() => session.close());
    session.open();
    await vi.advanceTimersByTimeAsync(0);
    const { trouble, troubleSince } = session.snapshot();
    renderBanner({ liveTrouble: trouble, troubleSince });

    // WHEN the time of the device is set back by an hour after 60 s, and the cut is 119 s old
    await act(() => vi.advanceTimersByTimeAsync(60_000));
    vi.setSystemTime(new Date(Date.now() - 3_600_000));
    await act(() => vi.advanceTimersByTimeAsync(59_000));

    // THEN the warning is not the strong one yet
    expect(screen.getByRole("status")).toHaveTextContent("Le live est en panne");

    // WHEN the cut is 120 s old
    await act(() => vi.advanceTimersByTimeAsync(1_000));

    // THEN it is
    expect(screen.getByRole("alert")).toHaveTextContent("Le live ne revient pas.");
  });

  it("warns strongly for an image that stays frozen", () => {
    // GIVEN an image frozen for 2 min
    renderBanner({ liveTrouble: "frozen", troubleSince: steadyNow() - DURABLE_CUT_MS });

    // THEN the warning is the strong one
    expect(screen.getByRole("alert")).toHaveTextContent("Le live ne revient pas.");
  });

  it("keeps the cause of the device when the cut is long: the live is not what is cut", () => {
    // GIVEN a device without a network, and a live lost for more than 2 min
    setOnLine(false);
    renderBanner({ liveTrouble: "broken", troubleSince: steadyNow() - 2 * DURABLE_CUT_MS });

    // THEN the banner still says the device has no network (the live is not the cause)
    expect(screen.getByRole("status")).toHaveTextContent("Cet appareil n'a plus de réseau.");
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });
});
