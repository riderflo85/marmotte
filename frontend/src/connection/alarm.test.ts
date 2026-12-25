import { beforeEach, describe, expect, it, vi } from "vitest";

import { AlarmController, type AlarmInput, type AlarmPlayer } from "./alarm.ts";
import { DURABLE_CUT_MS } from "./diagnosis.ts";

/** The instant the fake clock starts at (a test only reads differences). */
const START = 10_000_000;

/** A player that rings nothing: the test counts what the controller asked of it. */
class FakePlayer implements AlarmPlayer {
  unlocked = true;
  starts = 0;
  stops = 0;

  start(): void {
    this.starts += 1;
  }

  stop(): void {
    this.stops += 1;
  }

  isUnlocked(): boolean {
    return this.unlocked;
  }
}

/** The conditions of an alarm that is due: the babyphone was reached, it is in service, the page has been visible. */
function dueInput(overrides: Partial<AlarmInput> = {}): AlarmInput {
  return {
    lastContactAt: START,
    reachedSinceOpening: true,
    inServiceAtLastContact: true,
    maintenanceAtLastContact: false,
    visible: true,
    visibleSince: START,
    ...overrides,
  };
}

describe("AlarmController", () => {
  let clock: { now: number };
  let player: FakePlayer;
  let alarm: AlarmController;

  beforeEach(() => {
    clock = { now: START };
    player = new FakePlayer();
    alarm = new AlarmController(player, () => clock.now);
  });

  /** Moves the clock forward and tells the controller. */
  function updateAfter(ms: number, input: AlarmInput = dueInput()): void {
    clock.now = START + ms;
    alarm.update(input);
  }

  it("never rings without a contact since opening", () => {
    // GIVEN a babyphone that was never reached since the app opened (no contact, long after)
    // WHEN the controller is told, well after 2 min
    updateAfter(10 * DURABLE_CUT_MS, dueInput({ lastContactAt: null, reachedSinceOpening: false }));

    // THEN it does not ring: without a contact the app knows nothing of the babyphone
    expect(alarm.snapshot().ringing).toBe(false);
    expect(player.starts).toBe(0);
  });

  it.each([
    { name: "the stream says it was never reached", input: { reachedSinceOpening: false } },
    { name: "no contact time is known", input: { lastContactAt: null } },
  ])("does not ring when $name, even if the rest is due", ({ input }) => {
    // GIVEN every other condition met, and only one sign of a contact missing
    // WHEN 2 min pass
    updateAfter(DURABLE_CUT_MS, dueInput(input));

    // THEN it does not ring
    expect(alarm.snapshot().ringing).toBe(false);
    expect(player.starts).toBe(0);
  });

  it("never rings out of service", () => {
    // GIVEN a babyphone that was not in service at its last news (setup, no sieste launched)
    // WHEN 2 min pass without news
    updateAfter(DURABLE_CUT_MS, dueInput({ inServiceAtLastContact: false }));

    // THEN it does not ring
    expect(alarm.snapshot().ringing).toBe(false);
    expect(player.starts).toBe(0);
  });

  it("never rings in maintenance", () => {
    // GIVEN a babyphone in maintenance at its last news (an update that restarts the Pi is not a failure)
    // WHEN 2 min pass without news
    updateAfter(DURABLE_CUT_MS, dueInput({ maintenanceAtLastContact: true }));

    // THEN it does not ring
    expect(alarm.snapshot().ringing).toBe(false);
    expect(player.starts).toBe(0);
  });

  it("rings in silent surveillance", () => {
    // GIVEN a babyphone in service in the silent surveillance (no alert goes out: the live is all there is)
    // WHEN 2 min pass without news
    updateAfter(DURABLE_CUT_MS, dueInput());

    // THEN it rings: the in-service rule does not look at the mode, and the maintenance flag is off
    expect(alarm.snapshot().ringing).toBe(true);
    expect(player.starts).toBe(1);
  });

  it("rings at 120 s, not at 119 s", () => {
    // GIVEN a babyphone in service that answered at the start
    // WHEN 119.999 s pass without news
    updateAfter(DURABLE_CUT_MS - 1);

    // THEN it does not ring
    expect(alarm.snapshot().ringing).toBe(false);

    // WHEN the 120th second is reached
    updateAfter(DURABLE_CUT_MS);

    // THEN it rings
    expect(alarm.snapshot().ringing).toBe(true);
  });

  it("starts the player once while it rings, and stops it once when the babyphone comes back", () => {
    // GIVEN an alarm that rings
    updateAfter(DURABLE_CUT_MS);

    // WHEN the monitor goes on telling the controller, every second, that nothing changed
    for (let second = 1; second <= 30; second += 1) {
      updateAfter(DURABLE_CUT_MS + second * 1_000);
    }

    // THEN the sound was started once, not restarted at each tick
    expect(player.starts).toBe(1);
    expect(player.stops).toBe(0);

    // WHEN the babyphone speaks again
    updateAfter(DURABLE_CUT_MS + 31_000, dueInput({ lastContactAt: START + DURABLE_CUT_MS + 31_000 }));

    // THEN the sound stops, once, and the alarm is quiet
    expect(alarm.snapshot().ringing).toBe(false);
    expect(player.starts).toBe(1);
    expect(player.stops).toBe(1);
  });

  it("stops ringing when the page is hidden", () => {
    // GIVEN an alarm that rings
    updateAfter(DURABLE_CUT_MS);
    expect(alarm.snapshot().ringing).toBe(true);

    // WHEN the page is hidden
    updateAfter(DURABLE_CUT_MS + 1_000, dueInput({ visible: false }));

    // THEN the sound stops
    expect(alarm.snapshot().ringing).toBe(false);
    expect(player.stops).toBe(1);
  });

  it("stop silences until the next contact, then rearms", () => {
    // GIVEN an alarm that rings
    updateAfter(DURABLE_CUT_MS);
    expect(alarm.snapshot()).toMatchObject({ ringing: true, silenced: false });

    // WHEN the parent stops it
    alarm.stop();

    // THEN it is silenced, and the player was stopped
    expect(alarm.snapshot()).toMatchObject({ ringing: false, silenced: true });
    expect(player.stops).toBe(1);

    // WHEN the silence goes on for much longer, with no news
    updateAfter(10 * DURABLE_CUT_MS);

    // THEN it stays silent, and the sound is not started again
    expect(alarm.snapshot()).toMatchObject({ ringing: false, silenced: true });
    expect(player.starts).toBe(1);

    // WHEN the babyphone speaks again
    const contactAt = START + 10 * DURABLE_CUT_MS + 1_000;
    updateAfter(10 * DURABLE_CUT_MS + 1_000, dueInput({ lastContactAt: contactAt }));

    // THEN the alarm is armed again, and quiet
    expect(alarm.snapshot()).toMatchObject({ ringing: false, silenced: false });

    // WHEN it goes silent again for 2 min
    updateAfter(10 * DURABLE_CUT_MS + 1_000 + DURABLE_CUT_MS, dueInput({ lastContactAt: contactAt }));

    // THEN it rings again
    expect(alarm.snapshot().ringing).toBe(true);
    expect(player.starts).toBe(2);
  });

  it("stop does nothing while the alarm does not ring", () => {
    // GIVEN an alarm that does not ring
    updateAfter(1_000);

    // WHEN something stops it anyway
    alarm.stop();

    // THEN it is not silenced: the next real silence still rings
    expect(alarm.snapshot().silenced).toBe(false);
    updateAfter(DURABLE_CUT_MS);
    expect(alarm.snapshot().ringing).toBe(true);
  });

  it("hidden time does not count for the alarm", () => {
    // GIVEN a babyphone last heard 8 h ago, and a page that just came back to the front
    const eightHours = 8 * 60 * 60 * 1_000;
    clock.now = START + eightHours;
    const input = dueInput({ lastContactAt: START, visibleSince: clock.now });

    // WHEN the controller is told
    alarm.update(input);

    // THEN it does not ring: the silence is counted from the return to the front
    expect(alarm.snapshot().ringing).toBe(false);
    expect(player.starts).toBe(0);

    // WHEN 119 s pass, then 120 s
    clock.now += DURABLE_CUT_MS - 1_000;
    alarm.update(input);
    expect(alarm.snapshot().ringing).toBe(false);
    clock.now += 1_000;
    alarm.update(input);

    // THEN it rings 120 s after the return
    expect(alarm.snapshot().ringing).toBe(true);
  });

  it("counts from the last contact when it is more recent than the return to the front", () => {
    // GIVEN a page visible for an hour, whose babyphone spoke 100 s ago
    clock.now = START + 3_600_000;
    const input = dueInput({ lastContactAt: clock.now - 100_000, visibleSince: START });

    // WHEN the controller is told, then 19 s later, then 20 s later
    alarm.update(input);
    expect(alarm.snapshot().ringing).toBe(false);
    clock.now += 19_000;
    alarm.update(input);
    expect(alarm.snapshot().ringing).toBe(false);
    clock.now += 1_000;
    alarm.update(input);

    // THEN it rings 120 s after the contact
    expect(alarm.snapshot().ringing).toBe(true);
  });

  it("a clock set back during a cut does not delay the alarm", () => {
    // GIVEN a babyphone silent for 60 s
    updateAfter(60_000);

    // WHEN the clock of the device is set back by an hour, and 59 s pass
    const hour = 3_600_000;
    updateAfter(60_000 - hour);
    updateAfter(119_000 - hour);

    // THEN it does not ring: the silence is 119 s old
    expect(alarm.snapshot().ringing).toBe(false);

    // WHEN the 120th second of the silence is reached
    updateAfter(120_000 - hour);

    // THEN it rings, although the last contact is still in the future
    expect(alarm.snapshot().ringing).toBe(true);
  });

  it("goes on ringing when the clock is set back, then catches up with the last contact", () => {
    // GIVEN an alarm that rings
    updateAfter(DURABLE_CUT_MS);

    // WHEN the clock is set back by an hour, then reaches the time of the last contact again
    updateAfter(DURABLE_CUT_MS - 3_600_000);
    updateAfter(0);

    // THEN the sound never stopped
    expect(alarm.snapshot().ringing).toBe(true);
    expect(player.starts).toBe(1);
    expect(player.stops).toBe(0);
  });

  it("counts from now when the last contact is in the future", () => {
    // GIVEN a contact and a return to the front noted just before the clock was set back by an hour
    const input = dueInput({ lastContactAt: START + 3_600_000, visibleSince: START + 3_600_000 });
    updateAfter(0, input);
    expect(alarm.snapshot().ringing).toBe(false);

    // WHEN 2 min pass without news
    updateAfter(DURABLE_CUT_MS, input);

    // THEN it rings
    expect(alarm.snapshot().ringing).toBe(true);
  });

  it("reports whether the sound is unlocked", () => {
    // GIVEN a player that cannot ring yet (no touch since the app opened)
    player.unlocked = false;
    alarm.update(dueInput());

    // THEN the snapshot says so
    expect(alarm.snapshot().audioUnlocked).toBe(false);

    // WHEN the parent touches the screen and the player is unlocked
    player.unlocked = true;
    alarm.update(dueInput());

    // THEN the snapshot says so
    expect(alarm.snapshot().audioUnlocked).toBe(true);
  });

  it("gives the same snapshot until something changes, and tells its listeners only then", () => {
    // GIVEN a listener
    const listener = vi.fn();
    alarm.subscribe(listener);
    const before = alarm.snapshot();

    // WHEN the monitor tells the same thing three times
    updateAfter(1_000);
    updateAfter(2_000);
    updateAfter(3_000);

    // THEN the snapshot is the same object, and nobody was told
    expect(alarm.snapshot()).toBe(before);
    expect(listener).not.toHaveBeenCalled();

    // WHEN the alarm starts to ring
    updateAfter(DURABLE_CUT_MS);

    // THEN the snapshot is a new object, and the listener was told once
    expect(alarm.snapshot()).not.toBe(before);
    expect(listener).toHaveBeenCalledTimes(1);
    const ringing = alarm.snapshot();
    updateAfter(DURABLE_CUT_MS + 1_000);
    expect(alarm.snapshot()).toBe(ringing);
    expect(listener).toHaveBeenCalledTimes(1);

    // WHEN the parent stops it
    alarm.stop();

    // THEN the listener is told again
    expect(listener).toHaveBeenCalledTimes(2);
  });

  it("stops telling a listener that unsubscribed", () => {
    // GIVEN a listener that unsubscribed
    const listener = vi.fn();
    const unsubscribe = alarm.subscribe(listener);
    unsubscribe();

    // WHEN the alarm starts to ring
    updateAfter(DURABLE_CUT_MS);

    // THEN it was not told
    expect(listener).not.toHaveBeenCalled();
  });
});
