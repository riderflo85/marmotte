import { QueryClient } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, onTestFinished, vi, type Mock } from "vitest";

import { getStateQueryKey } from "../api/generated/@tanstack/react-query.gen";
import { PairingStore } from "../state/pairing.ts";
import { StateStream } from "../state/stateStream.ts";
import { fakeEventSources, type FakeEventSource } from "../test/fakeEventSource.ts";
import { fakePage, type FakePage } from "../test/fakePage.ts";
import { makeState } from "../test/stateFixture.ts";
import { AlarmController, type AlarmPlayer } from "./alarm.ts";
import { DURABLE_CUT_MS } from "./diagnosis.ts";
import { startConnectionMonitor } from "./monitor.ts";

/** The instant the fake clock starts at (a test only reads differences). */
const START = new Date("2026-12-09T10:00:00Z");

/** A player that rings nothing. */
function fakePlayer(): AlarmPlayer & { start: Mock<() => void>; stop: Mock<() => void> } {
  return { start: vi.fn<() => void>(), stop: vi.fn<() => void>(), isUnlocked: () => true };
}

describe("startConnectionMonitor", () => {
  let queryClient: QueryClient;
  let stream: StateStream;
  let instances: FakeEventSource[];
  let player: ReturnType<typeof fakePlayer>;
  let alarm: AlarmController;

  beforeEach(() => {
    vi.useFakeTimers();
    vi.setSystemTime(START);
    queryClient = new QueryClient();
    const sources = fakeEventSources();
    instances = sources.instances;
    stream = new StateStream(queryClient, { createEventSource: sources.create });
    stream.start();
    onTestFinished(() => stream.stop());
    player = fakePlayer();
    alarm = new AlarmController(player, () => Date.now());
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  /** Starts the monitor on a page, and stops it at the end of the test (it keeps an interval and a listener). */
  function startMonitor(page: FakePage): void {
    const stopMonitor = startConnectionMonitor({
      stream,
      alarm,
      queryClient,
      pairing: new PairingStore(null),
      doc: page.doc,
    });
    onTestFinished(stopMonitor);
  }

  it("a removed device stops ringing at once", () => {
    // GIVEN an alarm that rings: the sieste running, the babyphone silent for too long
    const pairing = new PairingStore(null);
    const page = fakePage();
    onTestFinished(startConnectionMonitor({ stream, alarm, queryClient, pairing, doc: page.doc }));
    instances[0]!.emit(makeState({ mode: "sieste", service: "sieste" }));
    vi.advanceTimersByTime(DURABLE_CUT_MS + 1_000);
    expect(alarm.snapshot().ringing).toBe(true);

    // WHEN the babyphone says this device is not paired
    pairing.markUnpaired();

    // THEN the alarm stops without waiting for the next second, and does not come back
    expect(player.stop).toHaveBeenCalledTimes(1);
    vi.advanceTimersByTime(DURABLE_CUT_MS);
    expect(player.start).toHaveBeenCalledTimes(1);
  });

  it("feeds the service and mode of the last state to the alarm", () => {
    // GIVEN a monitor on a visible page, and a babyphone in maintenance whose service is the sieste
    const page = fakePage();
    const update = vi.spyOn(alarm, "update");
    startMonitor(page);
    instances[0]!.emit(makeState({ mode: "maintenance", service: "sieste" }));
    const contactAt = Date.now();

    // WHEN a second goes by
    vi.advanceTimersByTime(1_000);

    // THEN the alarm got what the stream and the cache say: the last contact, its service and mode, the visibility
    expect(update).toHaveBeenLastCalledWith({
      lastContactAt: contactAt,
      reachedSinceOpening: true,
      inServiceAtLastContact: true,
      maintenanceAtLastContact: true,
      visible: true,
      visibleSince: START.getTime(),
    });

    // WHEN the babyphone sends a state out of service, in setup
    instances[0]!.emit(makeState({ mode: "setup", service: "none" }));
    vi.advanceTimersByTime(1_000);

    // THEN the alarm got that
    expect(update).toHaveBeenLastCalledWith(
      expect.objectContaining({ inServiceAtLastContact: false, maintenanceAtLastContact: false }),
    );
  });

  it("says out of service while no state is known", () => {
    // GIVEN a monitor, and a cache that holds no state
    const page = fakePage();
    const update = vi.spyOn(alarm, "update");
    startMonitor(page);
    expect(queryClient.getQueryData(getStateQueryKey())).toBeUndefined();

    // WHEN a second goes by
    vi.advanceTimersByTime(1_000);

    // THEN the babyphone was never reached, and it counts as out of service
    expect(update).toHaveBeenLastCalledWith({
      lastContactAt: null,
      reachedSinceOpening: false,
      inServiceAtLastContact: false,
      maintenanceAtLastContact: false,
      visible: true,
      visibleSince: START.getTime(),
    });
  });

  it("feeds the alarm every second, and no longer once stopped", () => {
    // GIVEN a monitor
    const page = fakePage();
    const update = vi.spyOn(alarm, "update");
    const stopMonitor = startConnectionMonitor({
      stream,
      alarm,
      queryClient,
      pairing: new PairingStore(null),
      doc: page.doc,
    });

    // THEN it has told nothing yet
    expect(update).not.toHaveBeenCalled();

    // WHEN 3 s go by
    vi.advanceTimersByTime(3_000);

    // THEN the alarm was told 3 times
    expect(update).toHaveBeenCalledTimes(3);

    // WHEN the monitor is stopped, and the time goes on, and the page changes
    stopMonitor();
    vi.advanceTimersByTime(5_000);
    page.hide();

    // THEN nothing more reaches the alarm or the stream
    expect(update).toHaveBeenCalledTimes(3);
  });

  it("coming back visible restarts the silence clock", () => {
    // GIVEN a monitor on a page that was hidden for 8 h
    const page = fakePage();
    const update = vi.spyOn(alarm, "update");
    const restart = vi.spyOn(stream, "restartSilenceClock");
    startMonitor(page);
    page.hide();

    // THEN hiding the page did not restart anything, and the alarm was told the page is hidden
    expect(restart).not.toHaveBeenCalled();
    expect(update).toHaveBeenLastCalledWith(expect.objectContaining({ visible: false }));
    vi.setSystemTime(new Date(START.getTime() + 8 * 60 * 60 * 1_000));
    const returnedAt = Date.now();

    // WHEN the page comes back to the front
    page.show();

    // THEN the silence clock restarted, and the alarm counts from this instant, without waiting for the next second
    expect(restart).toHaveBeenCalledTimes(1);
    expect(update).toHaveBeenLastCalledWith(expect.objectContaining({ visible: true, visibleSince: returnedAt }));
  });

  it("does not ring 8 h after the last contact, but 120 s after the return", () => {
    // GIVEN a babyphone in service that was heard, and a page hidden for 8 h without a tick
    const page = fakePage();
    startMonitor(page);
    instances[0]!.emit(makeState({ mode: "sieste", service: "sieste" }));
    page.hide();
    vi.setSystemTime(new Date(START.getTime() + 8 * 60 * 60 * 1_000));

    // WHEN it comes back to the front, and the babyphone says nothing
    page.show();
    vi.advanceTimersByTime(DURABLE_CUT_MS - 1_000);

    // THEN the alarm is quiet at 119 s
    expect(alarm.snapshot().ringing).toBe(false);

    // WHEN the 120th second is reached
    vi.advanceTimersByTime(1_000);

    // THEN it rings, once
    expect(alarm.snapshot().ringing).toBe(true);
    expect(player.start).toHaveBeenCalledTimes(1);
  });

  it("counts the silence from the return to the front after a short stay in the background", () => {
    // GIVEN a babyphone in service that spoke once, a page visible for 100 s with the monitor ticking every second
    const page = fakePage();
    startMonitor(page);
    instances[0]!.emit(makeState({ mode: "sieste", service: "sieste" }));
    const contactAt = Date.now();
    for (let second = 0; second < 100; second += 1) {
      vi.advanceTimersByTime(1_000);
    }

    // WHEN the page goes to the background for 2 s (no gap over 5 s: only `visibilitychange` can tell), then returns
    page.hide();
    vi.advanceTimersByTime(2_000);
    page.show();
    const returnedAt = Date.now();

    // THEN 19 s after the return the alarm is quiet, although 121 s have gone by since the last contact
    for (let second = 0; second < 19; second += 1) {
      vi.advanceTimersByTime(1_000);
    }
    expect(Date.now() - contactAt).toBe(100_000 + 2_000 + 19_000);
    expect(alarm.snapshot().ringing).toBe(false);

    // WHEN the return to the front is 119 s old, then 120 s old
    for (let second = 19; second < DURABLE_CUT_MS / 1_000 - 1; second += 1) {
      vi.advanceTimersByTime(1_000);
    }
    expect(Date.now() - returnedAt).toBe(DURABLE_CUT_MS - 1_000);
    expect(alarm.snapshot().ringing).toBe(false);
    vi.advanceTimersByTime(1_000);

    // THEN it rings 120 s after the return, not 120 s after the contact
    expect(alarm.snapshot().ringing).toBe(true);
  });

  it("a freeze of the page does not count as a silence either", () => {
    // GIVEN a babyphone in service that was heard, and a page that stays visible for the browser while it is frozen
    // for 8 h (no tick, no `visibilitychange`)
    const page = fakePage();
    startMonitor(page);
    instances[0]!.emit(makeState({ mode: "sieste", service: "sieste" }));
    vi.advanceTimersByTime(10_000);
    vi.setSystemTime(new Date(Date.now() + 8 * 60 * 60 * 1_000));

    // WHEN the timers fire again after the freeze, and the babyphone says nothing
    vi.advanceTimersByTime(1_000);

    // THEN the alarm is quiet: the silence is counted from the wake-up
    expect(alarm.snapshot().ringing).toBe(false);
    vi.advanceTimersByTime(DURABLE_CUT_MS - 2_000);
    expect(alarm.snapshot().ringing).toBe(false);

    // WHEN the 120th second after the wake-up is reached
    vi.advanceTimersByTime(2_000);

    // THEN it rings
    expect(alarm.snapshot().ringing).toBe(true);
  });

  it("rings 2 min after the start of a cut even if the clock is set back during it", () => {
    // GIVEN a babyphone in service that was heard, then silent for 60 s
    startMonitor(fakePage());
    instances[0]!.emit(makeState({ mode: "sieste", service: "sieste" }));
    vi.advanceTimersByTime(60_000);

    // WHEN the clock of the device is set back by an hour, and the cut is 119 s old
    vi.setSystemTime(new Date(Date.now() - 60 * 60 * 1_000));
    vi.advanceTimersByTime(59_000);

    // THEN the alarm is quiet
    expect(alarm.snapshot().ringing).toBe(false);

    // WHEN the cut is 121 s old (the second in which the clock moved is not counted)
    vi.advanceTimersByTime(2_000);

    // THEN it rings
    expect(alarm.snapshot().ringing).toBe(true);
  });

  it("stops the sound at once when the page is hidden", () => {
    // GIVEN an alarm that rings (a babyphone in service heard at the start, then silent for 2 min)
    const page = fakePage();
    startMonitor(page);
    instances[0]!.emit(makeState({ mode: "sieste", service: "sieste" }));
    vi.advanceTimersByTime(DURABLE_CUT_MS);
    expect(alarm.snapshot().ringing).toBe(true);

    // WHEN the page is hidden
    page.hide();

    // THEN the sound stops without waiting for the next second
    expect(alarm.snapshot().ringing).toBe(false);
    expect(player.stop).toHaveBeenCalledTimes(1);
  });
});
