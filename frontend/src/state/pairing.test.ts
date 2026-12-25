import { QueryClient } from "@tanstack/react-query";
import type { RouterHistory } from "@tanstack/react-router";
import { act, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, onTestFinished, vi } from "vitest";

import { onNotPaired } from "../api/client.ts";
import { getStateQueryKey } from "../api/generated/@tanstack/react-query.gen";
import { getState } from "../api/generated";
import { AlarmController } from "../connection/alarm.ts";
import { startConnectionMonitor } from "../connection/monitor.ts";
import { isSubscribed, setSubscribed, setWelcomeDone } from "../device/identity.ts";
import { WIDE_QUERY } from "../components/useMediaQuery.ts";
import { pairing, stateStream } from "../services.ts";
import { useFakeApi } from "../test/fakeApi.ts";
import { FakeEventSource } from "../test/fakeEventSource.ts";
import { stubLive } from "../test/fakeLive.ts";
import { stubMatchMedia } from "../test/fakeMatchMedia.ts";
import { renderApp } from "../test/renderApp.tsx";
import { makeState } from "../test/stateFixture.ts";
import { streamIs } from "../test/stream.ts";
import { followPairing, PairingStore } from "./pairing.ts";
import { CLOSED_RETRY_MS } from "./stateStream.ts";

beforeEach(() => {
  localStorage.clear();
  // The store of the app lives as long as the file: each test starts from a paired device.
  pairing.markPaired();
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
  vi.restoreAllMocks();
  localStorage.clear();
});

describe("PairingStore", () => {
  it("does not know at the start, then remembers that the device was paired", () => {
    // GIVEN a device that was never paired
    localStorage.clear();
    const store = new PairingStore(localStorage);
    expect(store.snapshot()).toBe("unknown");
    expect(store.wasPaired()).toBe(false);

    // WHEN it is paired, then removed
    store.markPaired();
    store.markUnpaired();

    // THEN it is unpaired, and it was paired: the next launch knows it too
    expect(store.snapshot()).toBe("unpaired");
    expect(store.wasPaired()).toBe(true);
    expect(new PairingStore(localStorage).wasPaired()).toBe(true);
    expect(localStorage.getItem("marmotte.paired")).toBe("true");
  });

  it("works without a storage, for as long as the app lives", () => {
    // GIVEN a browser that refuses the storage
    const store = new PairingStore(null);

    // WHEN the device is paired then removed
    store.markPaired();
    store.markUnpaired();

    // THEN the app still knows that it was paired
    expect(store.wasPaired()).toBe(true);
  });

  it("tells its listeners once for each change", () => {
    // GIVEN a listener
    const store = new PairingStore(localStorage);
    const listener = vi.fn();
    const unsubscribe = store.subscribe(listener);

    // WHEN several requests in flight answer 401 at once
    store.markUnpaired();
    store.markUnpaired();

    // THEN it heard one change only, and nothing after it stopped listening
    expect(listener).toHaveBeenCalledTimes(1);
    unsubscribe();
    store.markPaired();
    expect(listener).toHaveBeenCalledTimes(1);
  });
});

const REFUSED = { status: 401, body: { detail: "x", code: "not_paired" } };

describe("a refusal that comes late", () => {
  it("of a request sent before the pairing does not unpair the device", async () => {
    // GIVEN a request sent while the device was not paired yet, still without its answer
    let answer: (response: Response) => void = () => {};
    useFakeApi({ "GET /api/state": () => new Promise<Response>((resolve) => (answer = resolve)) });
    const store = new PairingStore(localStorage);
    store.markUnpaired();
    onTestFinished(onNotPaired(() => store.markUnpaired()));
    const early = getState({ throwOnError: true });
    await vi.waitFor(() => expect(answer).not.toBe(undefined));
    await new Promise((resolve) => setTimeout(resolve));

    // WHEN the device is paired, then the refusal arrives
    store.markPaired();
    answer(Response.json(REFUSED.body, { status: REFUSED.status }));
    await expect(early).rejects.toMatchObject({ code: "not_paired" });

    // THEN the device stays paired, and a request sent after the pairing still tells a removal
    expect(store.snapshot()).toBe("paired");
    const late = getState({ throwOnError: true });
    await new Promise((resolve) => setTimeout(resolve));
    answer(Response.json(REFUSED.body, { status: REFUSED.status }));
    await expect(late).rejects.toMatchObject({ code: "not_paired" });
    expect(store.snapshot()).toBe("unpaired");
  });
});

/** Follows the pairing of the app for the rest of the test, as `main.tsx` does. */
function follow(queryClient: QueryClient, router: Parameters<typeof followPairing>[0]["router"]): void {
  onTestFinished(followPairing({ pairing, stream: stateStream, queryClient, router, storage: localStorage }));
}

/** The paths the history of the app goes through from now on. */
function moves(router: { history: RouterHistory }): string[] {
  const paths: string[] = [];
  onTestFinished(router.history.subscribe(({ location }) => paths.push(location.pathname)));
  return paths;
}

/**
 * The app open on the live with a sieste running, wired as `main.tsx` wires it: its own stream (on a fake
 * `EventSource`), an alarm on a fake player, fake timers.
 */
async function watching() {
  vi.useFakeTimers();
  vi.spyOn(HTMLMediaElement.prototype, "play").mockResolvedValue();
  stubMatchMedia({ [WIDE_QUERY]: false });
  const state = makeState({ mode: "sieste", service: "sieste" });
  // The babyphone, until the test removes the device: from then on it refuses it.
  const device = { removed: false };
  const live = stubLive({
    "GET /api/state": () =>
      device.removed ? Response.json(REFUSED.body, { status: REFUSED.status }) : Response.json(state),
  });
  const sources: FakeEventSource[] = [];
  vi.stubGlobal(
    "EventSource",
    class extends FakeEventSource {
      constructor(url: string) {
        super(url);
        sources.push(this);
      }
    },
  );
  const { router, queryClient } = await renderApp("/live");
  const player = { start: vi.fn<() => void>(), stop: vi.fn<() => void>(), isUnlocked: () => true };
  const alarm = new AlarmController(player, () => Date.now());
  stateStream.start();
  onTestFinished(() => stateStream.stop());
  onTestFinished(startConnectionMonitor({ stream: stateStream, alarm, queryClient, pairing }));
  follow(queryClient, router);
  await act(async () => {
    sources[0]!.emit(state);
    await vi.advanceTimersByTimeAsync(1_000);
  });
  return { router, queryClient, live, sources, player, device };
}

describe("followPairing", () => {
  it("a removal during the live stops the live and never rings", async () => {
    // GIVEN a parent watching the live, the sieste running, the notifications on
    const { router, queryClient, live, sources, player, device } = await watching();
    expect(live.connections).toHaveLength(1);
    setSubscribed(localStorage);
    const paths = moves(router);
    // The code of the screen of the removal loads in real time, which the fake timers do not wait for: load it first.
    // https://tanstack.com/router/latest/docs/framework/react/guide/code-splitting
    await router.loadRouteChunk(router.routesByPath["/unpaired"]);

    // WHEN the device is removed: the babyphone closes the stream and answers 401 `not_paired`; 2 min 30 pass
    await act(async () => {
      device.removed = true;
      sources[0]!.fail();
      await vi.advanceTimersByTimeAsync(150_000);
    });

    // THEN the app says so: the live is closed for good, the stream is not opened again, nothing rang
    expect(pairing.snapshot()).toBe("unpaired");
    expect(router.state.location.pathname).toBe("/unpaired");
    expect(paths).toEqual(["/unpaired"]);
    expect(screen.getByRole("heading", { name: "Cet appareil n'est plus appairé" })).toBeInTheDocument();
    expect(live.connections.every((connection) => connection.closed)).toBe(true);
    expect(live.connections).toHaveLength(1);
    expect(sources).toHaveLength(1);
    expect(player.start).not.toHaveBeenCalled();
    // AND the cache is empty, and the device no longer counts as subscribed
    expect(
      queryClient
        .getQueryCache()
        .getAll()
        .filter((query) => query.state.data !== undefined),
    ).toEqual([]);
    expect(isSubscribed(localStorage)).toBe(false);

    // WHEN the parent goes back to the live
    await act(async () => {
      await router.navigate({ to: "/live" });
    });
    // THEN the screen of the removal stays
    expect(router.state.location.pathname).toBe("/unpaired");

    // WHEN the device is paired again
    await act(async () => {
      device.removed = false;
      pairing.markPaired();
      await vi.advanceTimersByTimeAsync(CLOSED_RETRY_MS);
    });

    // THEN the stream starts again, and the screen of the removal is left
    expect(sources).toHaveLength(2);
    expect(router.state.location.pathname).toBe("/");
  });

  it.each([
    { paired: "a device paired before", wasPaired: true, path: "/", to: "/unpaired" },
    { paired: "a device never paired", wasPaired: false, path: "/", to: "/welcome" },
    { paired: "a parent on the first launch", wasPaired: true, path: "/welcome", to: "/welcome" },
  ])("a 401 sends $paired on $path to $to, once", async ({ wasPaired, path, to }) => {
    // GIVEN the app open, its first launch over once, and a babyphone that does not know the device
    setWelcomeDone(localStorage);
    vi.spyOn(pairing, "wasPaired").mockReturnValue(wasPaired);
    stubMatchMedia({ [WIDE_QUERY]: false });
    useFakeApi({ "GET /api/state": REFUSED, "GET /api/notifications/vapid-key": REFUSED });
    const { router, queryClient, opening } = await renderApp(path);
    onTestFinished(() => stateStream.stop());
    follow(queryClient, router);
    const paths = moves(router);

    // WHEN the app opens
    await act(async () => {
      await opening.open();
    });

    // THEN one refusal is enough, and the app does not move twice
    await waitFor(() => expect(router.state.location.pathname).toBe(to));
    expect(pairing.snapshot()).toBe("unpaired");
    expect(paths.filter((moved) => moved !== path)).toEqual(to === path ? [] : [to]);
  });

  it("one opening leaves the screen of a removal when the device was paired again elsewhere", async () => {
    // GIVEN a removed device, paired again since in another tab (the cookie is shared): the babyphone answers
    stubMatchMedia({ [WIDE_QUERY]: false });
    useFakeApi({ "GET /api/state": { body: makeState() } });
    const { router, queryClient, opening } = await renderApp("/unpaired");
    vi.spyOn(stateStream, "start").mockImplementation(() => {});
    follow(queryClient, router);
    await act(async () => {
      pairing.markUnpaired();
    });

    // WHEN the app opens again, once
    await act(async () => {
      await opening.open();
    });

    // THEN it is on the state
    await waitFor(() => expect(router.state.location.pathname).toBe("/"));
  });

  it("the live closes at the refusal, even when the screen of the removal does not load", async () => {
    // GIVEN a parent watching the live, and a network too bad to load the code of the screen of the removal
    const { router, live, sources, device } = await watching();
    // The router waits for the code of a screen (`preload` of its component, when it is split) before showing it.
    const component = router.routesByPath["/unpaired"].options.component as { preload?: () => Promise<void> };
    const before = component.preload;
    const load = vi.fn(() => new Promise<void>(() => {}));
    component.preload = load;
    onTestFinished(() => {
      component.preload = before;
    });

    // WHEN the device is removed
    await act(async () => {
      device.removed = true;
      sources[0]!.fail();
      await vi.advanceTimersByTimeAsync(CLOSED_RETRY_MS + 1_000);
    });

    // THEN the screen did not come, and yet no image and no sound stay open
    expect(load).toHaveBeenCalled();
    expect(screen.queryByRole("heading", { name: "Cet appareil n'est plus appairé" })).not.toBeInTheDocument();
    expect(live.connections.every((connection) => connection.closed)).toBe(true);
  });

  it("a pairing learnt at last does not move the screen the parent is on", async () => {
    // GIVEN the setup open before the babyphone ever answered, then a sieste launched by another device
    stubMatchMedia({ [WIDE_QUERY]: false });
    vi.spyOn(HTMLMediaElement.prototype, "play").mockResolvedValue();
    stubLive({ "GET /api/state": () => Promise.reject(new TypeError("Failed to fetch")) });
    const { router, queryClient } = await renderApp("/setup?step=mic");
    const store = new PairingStore(localStorage);
    vi.spyOn(stateStream, "start").mockImplementation(() => {});
    onTestFinished(followPairing({ pairing: store, stream: stateStream, queryClient, router, storage: localStorage }));
    queryClient.setQueryData(getStateQueryKey(), makeState({ mode: "sieste", service: "sieste" }));

    // WHEN the first message of the stream marks the device paired
    await act(async () => {
      store.markPaired();
    });

    // THEN the screen stays: it moves at an opening or after an action of this device only (D113)
    expect(router.state.location.pathname).toBe("/setup");
  });
});

describe("the screens of a removed device", () => {
  it.each(["/", "/live", "/phones", "/settings", "/setup"])("%s leads to the screen of the removal", async (path) => {
    // GIVEN a removed device (Back, or the gesture of Android, can bring any screen)
    useFakeApi({ "GET /api/state": REFUSED });
    pairing.markUnpaired();

    // WHEN it opens the screen
    const { router } = await renderApp(path);

    // THEN
    expect(router.state.location.pathname).toBe("/unpaired");
  });

  it("a device never paired goes to the first launch", async () => {
    // GIVEN
    vi.spyOn(pairing, "wasPaired").mockReturnValue(false);
    useFakeApi({ "GET /api/state": REFUSED, "GET /api/notifications/vapid-key": REFUSED });
    pairing.markUnpaired();

    // WHEN, THEN
    const { router } = await renderApp("/phones");
    expect(router.state.location.pathname).toBe("/welcome");
  });

  it("a device paired again leaves for the live when a service is running", async () => {
    // GIVEN a paired device, a sieste running, on the screen of a removal
    stubMatchMedia({ [WIDE_QUERY]: false });
    vi.spyOn(HTMLMediaElement.prototype, "play").mockResolvedValue();
    const state = makeState({ mode: "sieste", service: "sieste" });
    stubLive({ "GET /api/state": { body: state } });
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    queryClient.setQueryData(getStateQueryKey(), state);

    // WHEN, THEN the baby shows first
    const { router } = await renderApp("/unpaired", { queryClient });
    expect(router.state.location.pathname).toBe("/live");
  });

  it("nothing is redirected while the pairing is not known", async () => {
    // GIVEN an app that heard nothing yet
    vi.spyOn(pairing, "snapshot").mockReturnValue("unknown");
    stubMatchMedia({ [WIDE_QUERY]: false });
    stubLive({ "GET /api/state": { body: makeState() } });
    vi.spyOn(HTMLMediaElement.prototype, "play").mockResolvedValue();

    // WHEN, THEN the live opens at once
    const { router } = await renderApp("/live");
    expect(router.state.location.pathname).toBe("/live");
  });

  it("says nothing of a babyphone that does not answer", async () => {
    // GIVEN a removed device whose stream was silent before the removal
    useFakeApi({ "GET /api/state": REFUSED });
    streamIs({ status: "silent", lastMessageAt: Date.now() - 45_000, reachedSinceOpening: true });
    pairing.markUnpaired();

    // WHEN
    await renderApp("/unpaired");

    // THEN no banner: the babyphone is fine, this device is not part of the nest
    expect(screen.queryByText(/ne répond pas/)).not.toBeInTheDocument();
  });
});
