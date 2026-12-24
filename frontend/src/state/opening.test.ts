import { QueryClient } from "@tanstack/react-query";
import { createMemoryHistory } from "@tanstack/react-router";
import { act, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, onTestFinished, vi } from "vitest";

import { REQUEST_TIMEOUT_MS } from "../api/client.ts";
import type { StateOut } from "../api/generated";
import { getStateQueryKey } from "../api/generated/@tanstack/react-query.gen";
import { startConnectionMonitor } from "../connection/monitor.ts";
import { setWelcomeDone } from "../device/identity.ts";
import { createAppRouter } from "../router.tsx";
import { alarm, alarmPlayer, stateStream } from "../services.ts";
import { WIDE_QUERY } from "../components/useMediaQuery.ts";
import { useFakeApi } from "../test/fakeApi.ts";
import { stubLive } from "../test/fakeLive.ts";
import { stubMatchMedia } from "../test/fakeMatchMedia.ts";
import { stubDocumentVisibility } from "../test/fakePage.ts";
import { renderApp } from "../test/renderApp.tsx";
import { makeState } from "../test/stateFixture.ts";
import { PairingStore } from "./pairing.ts";
import { OpeningController, openingTarget, REOPEN_AFTER_MS } from "./opening.ts";

/** The babyphone in the sieste: in service, whatever it shows. */
const IN_SERVICE = makeState({ mode: "sieste", service: "sieste" });

/** The babyphone in the setup: nothing launched. */
const OUT_OF_SERVICE = makeState();

beforeEach(() => {
  localStorage.clear();
});

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
  localStorage.clear();
});

describe("openingTarget", () => {
  it.each([
    // The first launch is not over: the welcome, from anywhere but the live and the welcome itself.
    { path: "/", welcomeDone: false, state: null, target: "/welcome" },
    { path: "/", welcomeDone: false, state: IN_SERVICE, target: "/welcome" },
    { path: "/phones", welcomeDone: false, state: null, target: "/welcome" },
    { path: "/welcome", welcomeDone: false, state: null, target: null },
    { path: "/live", welcomeDone: false, state: null, target: null },
    { path: "/live", welcomeDone: false, state: IN_SERVICE, target: null },
    // The first launch is over: the live when the babyphone is in service, the state otherwise.
    { path: "/", welcomeDone: true, state: IN_SERVICE, target: "/live" },
    { path: "/phones", welcomeDone: true, state: IN_SERVICE, target: "/live" },
    { path: "/setup", welcomeDone: true, state: IN_SERVICE, target: "/live" },
    { path: "/welcome", welcomeDone: true, state: IN_SERVICE, target: "/live" },
    { path: "/", welcomeDone: true, state: OUT_OF_SERVICE, target: null },
    { path: "/", welcomeDone: true, state: null, target: null },
    // The live is never left, whatever the mode.
    { path: "/live", welcomeDone: true, state: IN_SERVICE, target: null },
    { path: "/live", welcomeDone: true, state: OUT_OF_SERVICE, target: null },
    { path: "/live", welcomeDone: true, state: null, target: null },
  ] as const)("$path, first launch over: $welcomeDone, state $state.service gives $target", (input) => {
    // GIVEN where the app is, whether the first launch is over, and the state (or none)
    // WHEN the opening looks for where to go
    // THEN it gives the target of the rules of the design
    const { path, welcomeDone, state, target } = input;
    expect(openingTarget({ path, welcomeDone, state, pairing: "unknown", wasPaired: false })).toBe(target);
  });

  it.each([
    // Removed: the screen that says so, even from the live; a device never paired goes to the first launch.
    { path: "/", pairing: "unpaired", wasPaired: true, target: "/unpaired" },
    { path: "/live", pairing: "unpaired", wasPaired: true, target: "/unpaired" },
    { path: "/unpaired", pairing: "unpaired", wasPaired: true, target: null },
    { path: "/", pairing: "unpaired", wasPaired: false, target: "/welcome" },
    { path: "/live", pairing: "unpaired", wasPaired: false, target: "/welcome" },
    { path: "/welcome", pairing: "unpaired", wasPaired: false, target: null },
    // The parent is pairing the device again: the app does not pull them back.
    { path: "/welcome", pairing: "unpaired", wasPaired: true, target: null },
    // Not known yet: the usual rules.
    { path: "/live", pairing: "unknown", wasPaired: true, target: null },
  ] as const)("$path, $pairing, paired before: $wasPaired gives $target", ({ path, pairing, wasPaired, target }) => {
    // GIVEN a sieste, and what the app knows of the pairing
    // WHEN the opening looks for where to go, THEN
    expect(openingTarget({ path, welcomeDone: true, state: IN_SERVICE, pairing, wasPaired })).toBe(target);
  });

  it("a babyphone that restarts in a sieste is in service", () => {
    // GIVEN a babyphone that starts again with a sieste launched before the reboot
    const state = makeState({ mode: "starting", service: "sieste", startup_remaining_s: 90 });

    // WHEN the app opens on the state
    // THEN the target is the live: the service counts, not the mode
    expect(openingTarget({ path: "/", welcomeDone: true, state, pairing: "paired", wasPaired: true })).toBe("/live");
  });
});

/**
 * What a state read of the babyphone gives to the opening: a state, an error, a 502 of the proxy (`gateway`), no answer
 * at all, or an answer (the sieste) that the test lets through when it calls `release()`.
 */
type StateRead = StateOut | "error" | "gateway" | "never" | "deferred";

/**
 * An opening on a real router (in memory) at `path`, whose babyphone answers `GET /api/state` as `read` says (and
 * counts the reads in `reads`). The first launch is over unless `welcomeDone` is false. `update` says what the app
 * knows of a waiting version. The clock is `clock.now`, which a test moves.
 */
async function openingAt(
  path: string,
  options: {
    read?: StateRead;
    welcomeDone?: boolean;
    waiting?: boolean;
    resend?: () => Promise<void>;
    apply?: () => Promise<void>;
    storage?: Storage | null;
    queryClient?: QueryClient;
    pairing?: PairingStore;
  } = {},
) {
  const { read = OUT_OF_SERVICE, welcomeDone = true, waiting = false } = options;
  const reads = { count: 0 };
  let release = (): void => {};
  const gate = new Promise<void>((resolve) => {
    release = resolve;
  });
  // eslint-disable-next-line react-hooks/rules-of-hooks -- test helper, not a hook
  useFakeApi({
    "GET /api/state": () => {
      reads.count += 1;
      if (read === "never") {
        return new Promise<Response>(() => {});
      }
      if (read === "deferred") {
        return gate.then(() => Response.json(IN_SERVICE));
      }
      if (read === "gateway") {
        // nginx in front of a web service that is stopped: an HTML page, not the JSON of the API.
        return new Response("<html>502 Bad Gateway</html>", { status: 502, headers: { "Content-Type": "text/html" } });
      }
      return read === "error" ? new Response(null, { status: 500 }) : Response.json(read);
    },
  });
  if (welcomeDone) {
    setWelcomeDone(localStorage);
  }
  const queryClient = options.queryClient ?? new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const router = createAppRouter(queryClient, createMemoryHistory({ initialEntries: [path] }));
  await router.load();
  const clock = { now: 1_000_000 };
  const apply = vi.fn(options.apply ?? (() => Promise.resolve()));
  const resend = vi.fn(options.resend ?? (() => Promise.resolve()));
  const pairing = options.pairing ?? new PairingStore(localStorage);
  const opening = new OpeningController({
    pairing,
    router,
    queryClient,
    appUpdate: { isWaiting: () => waiting, apply },
    resend,
    storage: options.storage === undefined ? localStorage : options.storage,
    now: () => clock.now,
  });
  return { opening, router, queryClient, reads, clock, apply, resend, release, pairing };
}

describe("OpeningController.open", () => {
  it("the state is read once when the app opens on the live", async () => {
    // GIVEN an alert that opens the live of a babyphone that never answers
    const { opening, reads } = await openingAt("/live", { read: "never" });

    // WHEN the app opens
    await opening.open();

    // THEN the opening is over without the answer (the live does not wait), and the state was asked for once
    await vi.waitFor(() => expect(reads.count).toBe(1));
  });

  it("a state that answers marks the device paired", async () => {
    // GIVEN an app that does not know yet
    const { opening, pairing } = await openingAt("/", { read: OUT_OF_SERVICE });

    // WHEN the app opens
    await opening.open();

    // THEN
    expect(pairing.snapshot()).toBe("paired");
  });

  it("the first launch of a removed device is not left for the state", async () => {
    // GIVEN a parent pairing the device again, the welcome already over once
    const { opening, pairing, router } = await openingAt("/welcome", { read: "error" });
    pairing.markUnpaired();

    // WHEN the app opens
    await opening.open();

    // THEN they stay there
    expect(router.state.location.pathname).toBe("/welcome");
  });

  it("an answer that arrives after a removal does not pair the device again", async () => {
    // GIVEN a read of the state that is not over
    const { opening, pairing, router, release } = await openingAt("/", { read: "deferred" });
    const opened = opening.open();

    // WHEN the device is removed meanwhile, then the old answer arrives
    pairing.markUnpaired();
    release();
    await opened;

    // THEN the device stays unpaired, and the app does not go to the live
    expect(pairing.snapshot()).toBe("unpaired");
    expect(router.state.location.pathname).not.toBe("/live");
  });

  it("opening never leaves /live", async () => {
    // GIVEN an alert that was touched while the app was open on another screen: the window is on the live, and the
    // babyphone is out of service (the sieste ended since)
    const { opening, router } = await openingAt("/live", { read: OUT_OF_SERVICE });

    // WHEN the opening applies its rule
    await opening.open();

    // THEN the app is still on the live
    expect(router.state.location.pathname).toBe("/live");
  });

  it("opening never leaves /live, even in service and before the first launch is over", async () => {
    // GIVEN the live opened by an alert on a device whose first launch is not over, the babyphone in service
    const { opening, router, reads } = await openingAt("/live", { read: IN_SERVICE, welcomeDone: false });

    // WHEN the opening applies its rule
    await opening.open();

    // THEN the live stays (the baby comes first), and the state is read for the pairing alone
    expect(router.state.location.pathname).toBe("/live");
    await vi.waitFor(() => expect(reads.count).toBe(1));
  });

  it("launch in service goes to the live", async () => {
    // GIVEN the app launched on the state, the babyphone in the sieste
    const { opening, router } = await openingAt("/", { read: IN_SERVICE });

    // WHEN the opening applies its rule
    await opening.open();

    // THEN the app is on the live, and the state screen is not an entry of the history to go back to
    expect(router.state.location.pathname).toBe("/live");
    expect(router.history.canGoBack()).toBe(false);
  });

  it("launch while restarting a sieste goes to the live", async () => {
    // GIVEN a babyphone that restarts in the middle of a sieste (mode `starting`, service `sieste`)
    const state = makeState({ mode: "starting", service: "sieste", startup_remaining_s: 100 });
    const { opening, router } = await openingAt("/", { read: state });

    // WHEN the app opens
    await opening.open();

    // THEN it shows the live: "Terminer la sieste" is there, and the alarm is armed
    expect(router.state.location.pathname).toBe("/live");
  });

  it("launch out of service stays on the state", async () => {
    // GIVEN the app launched on the state, nothing launched on the babyphone
    const { opening, router } = await openingAt("/", { read: OUT_OF_SERVICE });

    // WHEN the opening applies its rule
    await opening.open();

    // THEN the app stays on the state
    expect(router.state.location.pathname).toBe("/");
  });

  it("an error reading the state stays on the state", async () => {
    // GIVEN a babyphone that answers with an error
    const { opening, router } = await openingAt("/", { read: "error" });

    // WHEN the opening applies its rule
    await opening.open();

    // THEN the app stays on the state (an error is no state)
    expect(router.state.location.pathname).toBe("/");
  });

  it("a 502 of the proxy reading the state leads where a babyphone that does not answer does", async () => {
    // GIVEN nginx that answers 502 because the web service is stopped, at the launch and at the end of the welcome
    const launch = await openingAt("/", { read: "gateway" });
    const afterWelcome = await openingAt("/welcome", { read: "gateway" });

    // WHEN the app opens
    await launch.opening.open();
    await afterWelcome.opening.open();

    // THEN both stay on the state, which tells the cut (an error is no state)
    expect(launch.router.state.location.pathname).toBe("/");
    expect(afterWelcome.router.state.location.pathname).toBe("/");
  });

  it("reads the state once, whatever the retries of the app", async () => {
    // GIVEN an app whose requests are tried twice (as the app's default), and a babyphone that answers with an error
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: 1 } } });
    const { opening, reads } = await openingAt("/", { read: "error", queryClient });

    // WHEN the opening reads the state
    await opening.open();

    // THEN it asked once: a second try would double the wait of a babyphone that does not answer
    expect(reads.count).toBe(1);
  });

  it("no answer within 8 s stays on the state", async () => {
    // GIVEN a babyphone that never answers (an address of the local network, reached from the 4G)
    vi.useFakeTimers();
    const { opening, router } = await openingAt("/", { read: "never" });

    // WHEN the opening waits for the state
    let done = false;
    const opened = opening.open().then(() => {
      done = true;
    });
    await vi.advanceTimersByTimeAsync(REQUEST_TIMEOUT_MS - 1);

    // THEN it is still waiting just before the 8 s
    expect(done).toBe(false);

    // WHEN the 8 s are over
    await vi.advanceTimersByTimeAsync(1);
    await opened;

    // THEN it gave up and the app stays on the state
    expect(done).toBe(true);
    expect(router.state.location.pathname).toBe("/");
  });

  it("first launch goes to welcome", async () => {
    // GIVEN a device whose first launch is not over
    const { opening, router, reads } = await openingAt("/", { welcomeDone: false });

    // WHEN the app opens
    await opening.open();

    // THEN the welcome shows at once, without waiting for the babyphone
    expect(router.state.location.pathname).toBe("/welcome");
    await vi.waitFor(() => expect(reads.count).toBe(1));
  });

  it("a device that cannot keep anything does not go to the welcome for ever", async () => {
    // GIVEN a browser that refuses the storage: the end of the welcome cannot be remembered
    const { opening, router } = await openingAt("/", { storage: null, read: IN_SERVICE, welcomeDone: false });

    // WHEN the app opens
    await opening.open();

    // THEN the first launch counts as over, or the welcome would come back at each opening
    expect(router.state.location.pathname).toBe("/live");
  });

  it("the end of the welcome goes to the live in service, to the state otherwise", async () => {
    // GIVEN a first launch that just ended, the babyphone in service
    const inService = await openingAt("/welcome", { read: IN_SERVICE });

    // WHEN the end of the welcome opens the app
    await inService.opening.open();

    // THEN the live shows, and Back does not return to the welcome
    expect(inService.router.state.location.pathname).toBe("/live");
    expect(inService.router.history.canGoBack()).toBe(false);

    // GIVEN the same end of the welcome with the babyphone out of service
    const outOfService = await openingAt("/welcome", { read: OUT_OF_SERVICE });

    // WHEN the app opens
    await outOfService.opening.open();

    // THEN the state shows (the welcome is over), and Back does not return to the welcome either
    expect(outOfService.router.state.location.pathname).toBe("/");
    expect(outOfService.router.history.canGoBack()).toBe(false);
  });

  it("the end of the welcome goes to the state when the babyphone does not answer", async () => {
    // GIVEN a first launch that just ended, the babyphone out of reach
    const { opening, router } = await openingAt("/welcome", { read: "error" });

    // WHEN the end of the welcome opens the app
    await opening.open();

    // THEN the state shows, with its message of a cut (not a welcome that never ends)
    expect(router.state.location.pathname).toBe("/");
  });

  it("a waiting update is applied before anything else", async () => {
    // GIVEN a new version that waits, and a babyphone in service (no route: the test fails if the state is read)
    const { opening, router, apply, resend, reads } = await openingAt("/", { waiting: true, read: IN_SERVICE });

    // WHEN the app opens
    await opening.open();

    // THEN the update is applied (the page reloads), and nothing else is done: no subscription, no read, no move
    expect(apply).toHaveBeenCalledTimes(1);
    expect(resend).not.toHaveBeenCalled();
    expect(reads.count).toBe(0);
    expect(router.state.location.pathname).toBe("/");
  });

  it("the subscription is resent at each opening, without waiting for it", async () => {
    // GIVEN a push service that never answers
    const { opening, resend } = await openingAt("/", { resend: () => new Promise<void>(() => {}) });

    // WHEN the app opens, twice
    await opening.open();
    await opening.open();

    // THEN the subscription was sent each time, and the opening did not wait for it
    expect(resend).toHaveBeenCalledTimes(2);
  });

  it.each([
    ["rejects", () => Promise.reject(new Error("push service down"))],
    [
      "throws at once",
      (): Promise<void> => {
        throw new Error("no service worker");
      },
    ],
  ])("a subscription that cannot be sent (%s) does not stop the opening", async (_how, resend) => {
    // GIVEN a subscription that fails
    const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
    const { opening, router } = await openingAt("/", { resend, read: IN_SERVICE });

    // WHEN the app opens
    await opening.open();

    // THEN the failure was logged, and the opening went on to the live
    expect(warn).toHaveBeenCalledWith("The subscription of this device could not be sent again.", expect.any(Error));
    expect(router.state.location.pathname).toBe("/live");
  });

  it("an update that cannot be applied does not leave the app unopened", async () => {
    // GIVEN a new version that waits, and whose application fails (the page does not reload)
    const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
    const { opening, router, resend } = await openingAt("/", {
      waiting: true,
      apply: () => Promise.reject(new Error("no worker to tell")),
      read: IN_SERVICE,
    });

    // WHEN the app opens
    await opening.open();

    // THEN the failure was logged, and the app opened as usual: the live of a babyphone in service
    expect(warn).toHaveBeenCalledWith("The new version of the app could not be applied.", expect.any(Error));
    expect(resend).toHaveBeenCalledTimes(1);
    expect(router.state.location.pathname).toBe("/live");
  });

  it.each(["/phones", "/live"] as const)("a parent who went to %s while the state was read stays there", async (to) => {
    // GIVEN an app opened on the state, whose read of the state is not over, the babyphone in the sieste
    const { opening, router, release } = await openingAt("/", { read: "deferred" });
    const opened = opening.open();

    // WHEN the parent goes elsewhere before the state comes, and then it comes
    await router.navigate({ to });
    release();
    await opened;

    // THEN the rule leaves the parent where they went (it was made for the screen the app opened on)
    expect(router.state.location.pathname).toBe(to);
  });

  it("two openings at the same time are one", async () => {
    // GIVEN an app that launches, and that comes back to the front before the state of the launch is read
    const { opening, router, reads, resend, release } = await openingAt("/", { read: "deferred" });
    const launch = opening.open();
    const comeback = opening.open();

    // THEN they are the same run
    expect(comeback).toBe(launch);

    // WHEN the state comes
    release();
    await Promise.all([launch, comeback]);

    // THEN the subscription was sent once, the state read once, and the app went to the live
    expect(resend).toHaveBeenCalledTimes(1);
    expect(reads.count).toBe(1);
    expect(router.state.location.pathname).toBe("/live");

    // AND the next opening is a run of its own
    await opening.open();
    expect(resend).toHaveBeenCalledTimes(2);
  });

  it("going back to / inside the app does not open the live", async () => {
    // GIVEN the app on the live, the babyphone in service
    const { opening, router, reads } = await openingAt("/live", { read: IN_SERVICE });
    await opening.open();
    await vi.waitFor(() => expect(reads.count).toBe(1));

    // WHEN the parent goes to the state by the nav bar
    await router.navigate({ to: "/" });

    // THEN the state shows and stays: only an opening sends to the live, and nothing else was read
    expect(router.state.location.pathname).toBe("/");
    expect(reads.count).toBe(1);
  });
});

describe("OpeningController.onVisibilityChange", () => {
  it("coming back after 61 s opens again, after 59 s does not", async () => {
    // GIVEN an app that opened once
    const { opening, clock, resend } = await openingAt("/");
    await opening.open();
    expect(resend).toHaveBeenCalledTimes(1);

    // WHEN it goes to the background and comes back 59 s later
    opening.onVisibilityChange(false);
    clock.now += 59_000;
    opening.onVisibilityChange(true);

    // THEN it does not open again
    expect(resend).toHaveBeenCalledTimes(1);

    // WHEN it goes to the background and comes back 61 s later
    opening.onVisibilityChange(false);
    clock.now += 61_000;
    opening.onVisibilityChange(true);

    // THEN it opens again
    expect(resend).toHaveBeenCalledTimes(2);
  });

  it("the delay is more than REOPEN_AFTER_MS, not exactly it", async () => {
    // GIVEN an app in the background
    const { opening, clock, resend } = await openingAt("/");
    opening.onVisibilityChange(false);

    // WHEN it comes back after exactly REOPEN_AFTER_MS
    clock.now += REOPEN_AFTER_MS;
    opening.onVisibilityChange(true);

    // THEN it does not open again
    expect(REOPEN_AFTER_MS).toBe(60_000);
    expect(resend).not.toHaveBeenCalled();
  });

  it("a return that was not preceded by a departure does not open", async () => {
    // GIVEN an app that was never seen leaving
    const { opening, clock, resend } = await openingAt("/");

    // WHEN it is told that it is visible, a long time after the start
    clock.now += 10 * REOPEN_AFTER_MS;
    opening.onVisibilityChange(true);

    // THEN nothing happens: there is no time spent hidden to count
    expect(resend).not.toHaveBeenCalled();
  });

  it("a return after a long time in the background goes to the live when in service", async () => {
    // GIVEN a parent who left the app on the phones screen, the babyphone in the sieste meanwhile
    const { opening, router, clock } = await openingAt("/phones", { read: IN_SERVICE });
    opening.onVisibilityChange(false);

    // WHEN the app comes back after an hour
    clock.now += 3_600_000;
    opening.onVisibilityChange(true);
    await opening.open();

    // THEN it counted as an opening: the live shows
    expect(router.state.location.pathname).toBe("/live");
  });

  it("a return after a long time in the background stays where it is out of service", async () => {
    // GIVEN a parent on the phones screen, the babyphone out of service
    const { opening, router, clock, reads } = await openingAt("/phones", { read: OUT_OF_SERVICE });
    opening.onVisibilityChange(false);

    // WHEN the app comes back after an hour, and its opening is over (`open` gives the run that the return started)
    clock.now += 3_600_000;
    opening.onVisibilityChange(true);
    await opening.open();

    // THEN the opening read the state once, and the app stays on the phones screen
    expect(reads.count).toBe(1);
    expect(router.state.location.pathname).toBe("/phones");
  });
});

describe("the opening on the screens of the app", () => {
  it("no answer within 8 s stays on the state with the message", async () => {
    // GIVEN the app opened on the state with a babyphone that never answers (the answer of the client is its timeout
    // after 8 s, as the real client gives), and a device with its first launch over
    vi.useFakeTimers();
    stubMatchMedia({ [WIDE_QUERY]: false });
    useFakeApi({
      "GET /api/state": () =>
        new Promise<Response>((_resolve, reject) => {
          setTimeout(() => reject(new DOMException("The operation timed out.", "TimeoutError")), REQUEST_TIMEOUT_MS);
        }),
    });
    setWelcomeDone(localStorage);
    const { router, opening } = await renderApp("/");
    expect(screen.getByRole("heading", { level: 1, name: "État" })).toBeInTheDocument();

    // WHEN the opening waits for the state and the 8 s pass
    const opened = opening.open();
    await act(async () => {
      await vi.advanceTimersByTimeAsync(REQUEST_TIMEOUT_MS);
      await opened;
    });

    // THEN the app stays on the state, which says that the babyphone does not answer. (That no alarm rings for a
    // babyphone that was never heard since the opening is the business of the monitor: `never rings without a contact
    // since opening`, in `connection/alarm.test.ts`; the test below covers what the opening adds.)
    expect(router.state.location.pathname).toBe("/");
    expect(screen.getByText("Le babyphone ne répond pas.")).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 1, name: "État" })).toBeInTheDocument();
  });

  it("the state read at the opening is no contact of the stream: the alarm does not ring on it", async () => {
    // GIVEN the app opened on a babyphone in service that answers `GET /api/state`, a monitor that feeds the alarm
    // (page in front, clock of the test), and a stream that never speaks
    vi.useFakeTimers();
    stubDocumentVisibility();
    stubMatchMedia({ [WIDE_QUERY]: false });
    vi.spyOn(HTMLMediaElement.prototype, "play").mockResolvedValue();
    vi.spyOn(alarmPlayer, "start").mockImplementation(() => {});
    vi.spyOn(alarmPlayer, "stop").mockImplementation(() => {});
    stubLive({ "GET /api/state": { body: IN_SERVICE } });
    setWelcomeDone(localStorage);
    const { queryClient, opening, router } = await renderApp("/");
    const stopMonitor = startConnectionMonitor({
      stream: stateStream,
      alarm,
      queryClient,
      pairing: new PairingStore(null),
    });
    onTestFinished(() => {
      stopMonitor();
      // The alarm of the app is shared by the tests of this file: armed again, quiet, out of service.
      alarm.update({
        lastContactAt: 2,
        reachedSinceOpening: true,
        inServiceAtLastContact: false,
        maintenanceAtLastContact: false,
        visible: true,
        visibleSince: 0,
      });
    });

    // WHEN the opening reads the state (the babyphone is in service: the app goes to the live), and 3 min pass
    await act(async () => {
      await opening.open();
    });
    expect(router.state.location.pathname).toBe("/live");
    await act(async () => {
      await vi.advanceTimersByTimeAsync(180_000);
    });

    // THEN the alarm does not ring: an answer to the opening is not a message of the stream
    expect(alarm.snapshot().ringing).toBe(false);

    // WHEN the stream does speak once, then falls silent for 2 min
    vi.spyOn(stateStream, "snapshot").mockReturnValue({
      status: "silent",
      lastMessageAt: Date.now(),
      reachedSinceOpening: true,
    });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(121_000);
    });

    // THEN the alarm rings (the monitor and the alarm were alive all along, so the first check was not vacuous)
    expect(alarm.snapshot().ringing).toBe(true);
  });

  it("the state read at the opening is a real state: the screen shows it", async () => {
    // GIVEN the app opened on the state of a babyphone out of service, with nothing in the cache yet
    stubMatchMedia({ [WIDE_QUERY]: false });
    useFakeApi({ "GET /api/state": { body: OUT_OF_SERVICE } });
    setWelcomeDone(localStorage);
    const { queryClient, opening } = await renderApp("/");

    // WHEN the opening reads it
    await act(async () => {
      await opening.open();
    });

    // THEN it is in the cache (a real answer of the babyphone may be written there)
    expect(queryClient.getQueryData(getStateQueryKey())).toEqual(OUT_OF_SERVICE);
  });
});
