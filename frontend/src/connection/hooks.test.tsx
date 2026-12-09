import { act, renderHook } from "@testing-library/react";
import { afterEach, describe, expect, it, onTestFinished, vi } from "vitest";

import { AlarmController, type AlarmInput, type AlarmPlayer } from "./alarm.ts";
import { DURABLE_CUT_MS } from "./diagnosis.ts";
import { useAlarm, useOnline, useScreenWakeLock } from "./hooks.ts";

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
