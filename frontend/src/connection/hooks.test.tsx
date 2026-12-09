import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, describe, expect, it, onTestFinished, vi } from "vitest";

import { getStateQueryKey } from "../api/generated/@tanstack/react-query.gen";
import { StateStream } from "../state/stateStream.ts";
import { useFakeApi } from "../test/fakeApi.ts";
import { fakeEventSources } from "../test/fakeEventSource.ts";
import { fakePage } from "../test/fakePage.ts";
import { makeState } from "../test/stateFixture.ts";
import { AlarmController, type AlarmInput, type AlarmPlayer } from "./alarm.ts";
import { DURABLE_CUT_MS } from "./diagnosis.ts";
import { useAlarm, useBabyphoneSilent, useOnline, usePageVisible, useScreenWakeLock } from "./hooks.ts";

/** Makes `navigator.onLine` say what the test wants, and puts it back at the end. */
function setOnLine(value: boolean): void {
  vi.spyOn(navigator, "onLine", "get").mockReturnValue(value);
}

describe("useOnline", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("follows the online and offline events of the window", () => {
    // GIVEN a device on the network
    setOnLine(true);
    const { result } = renderHook(() => useOnline());
    expect(result.current).toBe(true);

    // WHEN the network goes away
    act(() => {
      setOnLine(false);
      window.dispatchEvent(new Event("offline"));
    });

    // THEN the hook says so
    expect(result.current).toBe(false);

    // WHEN it comes back
    act(() => {
      setOnLine(true);
      window.dispatchEvent(new Event("online"));
    });

    // THEN the hook says so
    expect(result.current).toBe(true);
  });

  it("stops listening when the component goes away", () => {
    // GIVEN a hook that listens
    const added = vi.spyOn(window, "addEventListener");
    const removed = vi.spyOn(window, "removeEventListener");
    const { unmount } = renderHook(() => useOnline());
    const listened = added.mock.calls.map(([type]) => type).filter((type) => type === "online" || type === "offline");

    // WHEN the component goes away
    unmount();

    // THEN it removed what it added
    const unlistened = removed.mock.calls
      .map(([type]) => type)
      .filter((type) => type === "online" || type === "offline");
    expect(listened.toSorted()).toEqual(["offline", "online"]);
    expect(unlistened.toSorted()).toEqual(["offline", "online"]);
  });
});

/** A controller on a player that rings nothing, with a clock the test moves. */
function makeAlarm(): { alarm: AlarmController; clock: { now: number }; player: AlarmPlayer } {
  const clock = { now: 1_000_000 };
  const player: AlarmPlayer = { start: () => {}, stop: () => {}, isUnlocked: () => true };
  return { alarm: new AlarmController(player, () => clock.now), clock, player };
}

const DUE: AlarmInput = {
  lastContactAt: 1_000_000,
  reachedSinceOpening: true,
  inServiceAtLastContact: true,
  maintenanceAtLastContact: false,
  visible: true,
  visibleSince: 1_000_000,
};

describe("useAlarm", () => {
  it("follows the alarm and can stop it", () => {
    // GIVEN an alarm that is quiet
    const { alarm, clock } = makeAlarm();
    const { result } = renderHook(() => useAlarm(alarm));
    expect(result.current).toMatchObject({ ringing: false, silenced: false, audioUnlocked: true });

    // WHEN it starts to ring
    act(() => {
      clock.now += DURABLE_CUT_MS;
      alarm.update(DUE);
    });

    // THEN the hook says so
    expect(result.current.ringing).toBe(true);

    // WHEN the screen stops it
    act(() => {
      result.current.stop();
    });

    // THEN it is silenced
    expect(result.current).toMatchObject({ ringing: false, silenced: true });
  });

  it("stops listening when the component goes away", () => {
    // GIVEN an alarm that counts its listeners, and a component that follows it
    const { alarm } = makeAlarm();
    const subscribe = alarm.subscribe.bind(alarm);
    let listeners = 0;
    vi.spyOn(alarm, "subscribe").mockImplementation((listener) => {
      listeners += 1;
      const unsubscribe = subscribe(listener);
      return () => {
        listeners -= 1;
        unsubscribe();
      };
    });
    const { unmount } = renderHook(() => useAlarm(alarm));

    // THEN the component listens
    expect(listeners).toBe(1);

    // WHEN the component goes away
    unmount();

    // THEN the listener was removed
    expect(listeners).toBe(0);
  });
});

describe("useScreenWakeLock", () => {
  /** Gives `navigator` the Screen Wake Lock API for the test. */
  function provideWakeLock(): { request: ReturnType<typeof vi.fn>; released: () => number } {
    let released = 0;
    const request = vi.fn(async () => ({
      released: false,
      release: async () => {
        released += 1;
      },
      addEventListener: () => {},
    }));
    Object.defineProperty(navigator, "wakeLock", { configurable: true, value: { request } });
    onTestFinished(() => {
      Reflect.deleteProperty(navigator, "wakeLock");
    });
    return { request, released: () => released };
  }

  it("holds the lock while active and releases it when it is no longer", async () => {
    // GIVEN a browser with the API and a screen that is not asking yet
    const { request, released } = provideWakeLock();
    const { rerender } = renderHook(({ active }) => useScreenWakeLock(active), { initialProps: { active: false } });
    expect(request).not.toHaveBeenCalled();

    // WHEN the screen asks to stay on
    rerender({ active: true });
    await vi.waitFor(() => expect(request).toHaveBeenCalledTimes(1));

    // THEN a lock was asked for, and not released
    expect(released()).toBe(0);

    // WHEN it no longer asks
    rerender({ active: false });
    await vi.waitFor(() => expect(released()).toBe(1));
  });

  it("releases the lock when the component goes away", async () => {
    // GIVEN a component that holds the lock
    const { request, released } = provideWakeLock();
    const { unmount } = renderHook(() => useScreenWakeLock(true));
    await vi.waitFor(() => expect(request).toHaveBeenCalledTimes(1));

    // WHEN it goes away
    unmount();

    // THEN the lock is released
    await vi.waitFor(() => expect(released()).toBe(1));
  });
});

describe("usePageVisible", () => {
  it("follows the visibility of the page", () => {
    // GIVEN a page that is in front
    const page = fakePage();
    const { result } = renderHook(() => usePageVisible(page.doc));
    expect(result.current).toBe(true);

    // WHEN the app goes to the background
    act(() => {
      page.hide();
    });

    // THEN the hook says the page is hidden
    expect(result.current).toBe(false);

    // WHEN it comes back
    act(() => {
      page.show();
    });

    // THEN the hook says the page is visible
    expect(result.current).toBe(true);
  });

  it("stops listening when the component goes away", () => {
    // GIVEN a hook that listens to a page
    const page = fakePage();
    const added = vi.spyOn(page.doc, "addEventListener");
    const removed = vi.spyOn(page.doc, "removeEventListener");
    const { unmount } = renderHook(() => usePageVisible(page.doc));

    // WHEN the component goes away
    unmount();

    // THEN it removed the very listener it added, and only that one
    expect(added.mock.calls).toHaveLength(1);
    expect(removed.mock.calls).toHaveLength(1);
    expect(added.mock.calls[0]![0]).toBe("visibilitychange");
    expect(removed.mock.calls[0]![0]).toBe("visibilitychange");
    expect(removed.mock.calls[0]![1]).toBe(added.mock.calls[0]![1]);
  });
});

describe("useBabyphoneSilent", () => {
  /** A stream on a fake source, started, and a cache for it; `useFakeApi` answers the first read of the state. */
  function setup(stateRoute: Parameters<typeof useFakeApi>[0]["GET /api/state"]) {
    // eslint-disable-next-line react-hooks/rules-of-hooks -- test helper, not a hook
    useFakeApi({ "GET /api/state": stateRoute });
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const sources = fakeEventSources();
    const stream = new StateStream(queryClient, { createEventSource: sources.create });
    stream.start();
    onTestFinished(() => stream.stop());
    function Wrapper({ children }: { children: ReactNode }) {
      return <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>;
    }
    return { queryClient, sources, stream, wrapper: Wrapper };
  }

  it("is false while the stream connects and nothing has failed", () => {
    // GIVEN a stream that is connecting and a state that is being read
    const { stream, wrapper } = setup({ body: makeState() });

    // WHEN a component asks
    const { result } = renderHook(() => useBabyphoneSilent(stream), { wrapper });

    // THEN the babyphone is not called silent yet
    expect(result.current).toBe(false);
  });

  it("is false while the stream is live", () => {
    // GIVEN a stream that received a state
    const { stream, sources, queryClient, wrapper } = setup({ body: makeState() });
    sources.instances[0]!.emit(makeState());
    expect(queryClient.getQueryData(getStateQueryKey())).toBeDefined();

    // WHEN a component asks
    const { result } = renderHook(() => useBabyphoneSilent(stream), { wrapper });

    // THEN the babyphone answers
    expect(result.current).toBe(false);
  });

  it("is true when the stream is silent", () => {
    // GIVEN a stream that was live, then said nothing for 20 s
    vi.useFakeTimers();
    onTestFinished(() => {
      vi.useRealTimers();
    });
    const { stream, sources, wrapper } = setup({ body: makeState() });
    sources.instances[0]!.emit(makeState());
    const { result } = renderHook(() => useBabyphoneSilent(stream), { wrapper });
    expect(result.current).toBe(false);

    // WHEN the silence lasts
    act(() => {
      vi.advanceTimersByTime(20_000);
    });

    // THEN the babyphone is silent
    expect(result.current).toBe(true);
  });

  it("is true when the babyphone was never reached and the first read failed", async () => {
    // GIVEN a babyphone that never answered since the app opened: the read of its state fails
    const { stream, wrapper } = setup({ status: 500 });

    // WHEN a component asks
    const { result } = renderHook(() => useBabyphoneSilent(stream), { wrapper });

    // THEN, once the read has failed, the babyphone is silent
    await waitFor(() => expect(result.current).toBe(true));
  });

  it("is false when a later read of the state fails but the stream has reached the babyphone", async () => {
    // GIVEN a stream that reached the babyphone, whose state is in the cache
    const { stream, sources, queryClient, wrapper } = setup({ status: 500 });
    sources.instances[0]!.emit(makeState());
    const { result } = renderHook(() => useBabyphoneSilent(stream), { wrapper });
    expect(result.current).toBe(false);

    // WHEN the state is read again, and the read fails (the cache keeps the state the stream wrote)
    await act(async () => {
      await queryClient.invalidateQueries({ queryKey: getStateQueryKey() });
    });
    await waitFor(() => expect(queryClient.getQueryState(getStateQueryKey())?.status).toBe("error"));

    // THEN the babyphone is not silent: the stream reached it
    expect(result.current).toBe(false);
  });

  it("is false when the first read failed but the stream has reached the babyphone", async () => {
    // GIVEN a first read that fails, and a stream that then receives a state
    const { stream, sources, queryClient, wrapper } = setup({ status: 500 });
    const { result } = renderHook(() => useBabyphoneSilent(stream), { wrapper });
    await waitFor(() => expect(result.current).toBe(true));

    // WHEN the stream brings a state
    act(() => {
      sources.instances[0]!.emit(makeState());
    });

    // THEN the babyphone has answered: it is not silent
    expect(queryClient.getQueryData(getStateQueryKey())).toBeDefined();
    expect(result.current).toBe(false);
  });
});
