import { act, fireEvent, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { getStateQueryKey } from "../api/generated/@tanstack/react-query.gen";
import type { StateOut } from "../api/generated";
import type { FakeRoute } from "../test/fakeApi.ts";
import { renderAppWithState } from "../test/renderAppWithState.tsx";
import { ringAlarm } from "../test/ringAlarm.ts";
import { type DeepPartial, makePhone, makeState } from "../test/stateFixture.ts";
import { streamIs } from "../test/stream.ts";

const BUTTON = "Redémarrer le babyphone";
const TITLE = "Redémarrer le babyphone ?";
const RESTARTING = "Le babyphone redémarre…";
const CUT = "Le live sera coupé, jusqu'à 2 min 30.";
const ACCEPTED: FakeRoute = { status: 202 };

/** A babyphone in a sieste whose detection is failed: it may be restarted. */
function failing(overrides: DeepPartial<StateOut> = {}): StateOut {
  return makeState({
    mode: "sieste",
    service: "sieste",
    recipients: [makePhone()],
    detection: { status: "failed", warning: "failed" },
    reboot_allowed: true,
    ...overrides,
  });
}

async function wait(ms: number): Promise<void> {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
}

/** Opens the state screen under fake timers, on a babyphone that answers `route` to a restart. */
async function open(state: StateOut = failing(), route: FakeRoute = ACCEPTED) {
  vi.useFakeTimers();
  const rendered = await renderAppWithState(state, { routes: { "POST /api/reboot": route } });
  /** The stream brings a state. */
  const brings = async (next: StateOut): Promise<void> => {
    await act(async () => {
      rendered.queryClient.setQueryData(getStateQueryKey(), next);
      await vi.advanceTimersByTimeAsync(0);
    });
  };
  return { ...rendered, brings };
}

/** The stream is in `status` from now on: the screen sees it at its next tick. */
async function stream(status: "live" | "silent" | "connecting"): Promise<void> {
  streamIs({ status, lastMessageAt: Date.now(), reachedSinceOpening: true });
  await wait(1000);
}

async function press(name: string): Promise<void> {
  await act(async () => {
    fireEvent.click(screen.getByRole("button", { name }));
    await vi.advanceTimersByTimeAsync(0);
  });
}

async function restart(): Promise<void> {
  await press(BUTTON);
  await press("Redémarrer");
}

describe("RebootButton", () => {
  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
    localStorage.clear();
  });

  it("is not there when nothing may be repaired by a restart", async () => {
    // GIVEN / WHEN
    await open(failing({ reboot_allowed: false }));

    // THEN
    expect(screen.queryByRole("button", { name: BUTTON })).not.toBeInTheDocument();
  });

  it("is not there when the babyphone says nothing", async () => {
    // GIVEN a silent stream
    streamIs({ status: "silent", lastMessageAt: Date.now(), reachedSinceOpening: true });

    // WHEN
    await open();

    // THEN
    expect(screen.queryByRole("button", { name: BUTTON })).not.toBeInTheDocument();
  });

  it.each([
    ["sieste", { mode: "sieste", service: "sieste" }, `${CUT} La Sieste reprendra seule.`],
    ["silent", { mode: "silent", service: "silent" }, `${CUT} La Surveillance reprendra seule.`],
    ["out of service", { mode: "setup", service: "none" }, CUT],
  ] as const)("asks first, and says what comes back (%s)", async (_case, overrides, message) => {
    // GIVEN
    const { requests } = await open(failing(overrides));

    // WHEN
    await press(BUTTON);

    // THEN nothing is sent yet
    const dialog = screen.getByRole("dialog", { name: TITLE });
    expect(within(dialog).getByText(message)).toBeInTheDocument();
    expect(requests).toEqual([]);
  });

  it("sends nothing when the parent gives up", async () => {
    // GIVEN
    const { requests } = await open();
    await press(BUTTON);

    // WHEN
    await press("Annuler");

    // THEN
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(requests).toEqual([]);
  });

  it("says that the babyphone restarts, even once no restart is offered any more", async () => {
    // GIVEN
    const { requests, brings } = await open();

    // WHEN
    await restart();

    // THEN
    expect(requests).toEqual(["POST /api/reboot"]);
    expect(screen.getByRole("status", { name: "" })).toHaveTextContent(RESTARTING);
    expect(screen.queryByRole("button", { name: BUTTON })).not.toBeInTheDocument();

    // AND it stays when the failure is gone and when the stream is silent
    await brings(failing({ reboot_allowed: false }));
    await stream("silent");
    expect(screen.getByText(RESTARTING)).toBeInTheDocument();
  });

  it("is over when the babyphone starts again", async () => {
    // GIVEN
    const { brings } = await open();
    await restart();

    // WHEN
    await brings(failing({ mode: "starting", reboot_allowed: false }));

    // THEN
    expect(screen.queryByText(RESTARTING)).not.toBeInTheDocument();
  });

  it("is over at the first state after a cut, in the Surveillance too", async () => {
    // GIVEN a surveillance, which never goes through `starting`
    const { brings } = await open(failing({ mode: "silent", service: "silent" }));
    await restart();

    // WHEN the stream is cut, then a state comes again
    await stream("silent");
    expect(screen.getByText(RESTARTING)).toBeInTheDocument();
    await brings(failing({ mode: "silent", service: "silent", reboot_allowed: false }));
    await stream("live");

    // THEN
    expect(screen.queryByText(RESTARTING)).not.toBeInTheDocument();
  });

  it("is over after 3 min", async () => {
    // GIVEN
    await open();
    await restart();

    // WHEN / THEN
    await wait(178_000);
    expect(screen.getByText(RESTARTING)).toBeInTheDocument();
    await wait(3_000);
    expect(screen.queryByText(RESTARTING)).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: BUTTON })).toBeInTheDocument();
  });

  it("writes a refusal, and takes it off 10 s after the restart is no longer offered", async () => {
    // GIVEN a failure that ended meanwhile
    const { brings } = await open(failing(), {
      status: 409,
      body: { code: "reboot_not_needed", detail: "Nothing to repair." },
    });

    // WHEN
    await restart();

    // THEN it stays as long as the button is offered
    await wait(60_000);
    expect(screen.getByRole("alert")).toHaveTextContent("Le babyphone n'a plus rien à réparer.");

    // AND 10 s once it is not
    await brings(failing({ detection: { status: "ok", warning: "none" }, reboot_allowed: false }));
    await wait(9_000);
    expect(screen.getByText("Le babyphone n'a plus rien à réparer.")).toBeInTheDocument();
    await wait(1_000);
    expect(screen.queryByText("Le babyphone n'a plus rien à réparer.")).not.toBeInTheDocument();
  });

  it("writes its own words for a failure that has none", async () => {
    // GIVEN
    await open(failing(), { status: 500 });

    // WHEN
    await restart();

    // THEN
    expect(screen.getByRole("alert")).toHaveTextContent("Le redémarrage n'a pas pu être demandé. Réessaie.");
    expect(screen.getByRole("button", { name: BUTTON })).toBeEnabled();
  });

  it("counts a cut that comes before the answer", async () => {
    // GIVEN a request that is not answered yet
    let answer: (response: Response) => void = () => {};
    await open(failing(), () => new Promise<Response>((resolve) => (answer = resolve)));
    await restart();

    // WHEN the stream is cut and comes back before the 202
    await stream("silent");
    await stream("live");
    await act(async () => {
      answer(new Response(null, { status: 202 }));
      await vi.advanceTimersByTimeAsync(0);
    });

    // THEN the restart is already over
    expect(screen.queryByText(RESTARTING)).not.toBeInTheDocument();
  });

  it("cannot be asked a second time while the request is under way", async () => {
    // GIVEN / WHEN
    await open(failing(), () => new Promise<Response>(() => {}));
    await restart();

    // THEN
    expect(screen.getByRole("button", { name: BUTTON })).toBeDisabled();
  });

  it("keeps a refusal when the restart is offered again within the 10 s", async () => {
    // GIVEN a refusal, then a restart that is no longer offered for 5 s
    const { brings } = await open(failing(), { status: 500 });
    await restart();
    await brings(failing({ reboot_allowed: false }));
    await wait(5_000);

    // WHEN it is offered again
    await brings(failing());
    await wait(10_000);

    // THEN the refusal stays
    expect(screen.getByRole("alert")).toBeInTheDocument();
  });

  it("closes its window when the alarm rings", async () => {
    // GIVEN
    await open();
    await press(BUTTON);

    // WHEN
    ringAlarm(true);

    // THEN
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("closes its window when the restart is no longer offered", async () => {
    // GIVEN
    const { brings } = await open();
    await press(BUTTON);

    // WHEN the failure ends, then comes back
    await brings(failing({ reboot_allowed: false }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    await brings(failing());

    // THEN the window does not come back by itself
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });
});
