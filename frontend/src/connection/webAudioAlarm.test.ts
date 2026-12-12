import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { installAudioUnlock, WebAudioAlarmPlayer } from "./webAudioAlarm.ts";

/** An oscillator that remembers how it was set and when it was told to start and stop. */
class FakeOscillator {
  readonly frequency = { value: 0 };
  connectedTo: unknown = null;
  startedAt: number | null = null;
  stoppedAt: number | null = null;
  /** Every call of `stop`, with its argument: a beep is stopped by itself at its end, and by the player at `stop()`. */
  readonly stopCalls: (number | undefined)[] = [];

  connect(destination: unknown): unknown {
    this.connectedTo = destination;
    return destination;
  }

  start(when?: number): void {
    this.startedAt = when ?? 0;
  }

  stop(when?: number): void {
    this.stopCalls.push(when);
    this.stoppedAt = when ?? 0;
  }
}

/** An `AudioContext` that makes no sound: it starts `suspended`, runs once resumed, and keeps what it was asked. */
class FakeAudioContext {
  static instances: FakeAudioContext[] = [];
  state = "suspended";
  currentTime = 0;
  readonly destination = { name: "speakers" };
  readonly oscillators: FakeOscillator[] = [];
  resumes = 0;
  /** When `true`, `resume()` fails (a context that the browser closed). */
  failToResume = false;

  constructor() {
    FakeAudioContext.instances.push(this);
  }

  async resume(): Promise<void> {
    this.resumes += 1;
    if (this.failToResume) {
      throw new DOMException("closed", "InvalidStateError");
    }
    this.state = "running";
  }

  createOscillator(): FakeOscillator {
    const oscillator = new FakeOscillator();
    this.oscillators.push(oscillator);
    return oscillator;
  }
}

/** The navigator of a phone: it vibrates, and iOS lets the page choose how its audio is played. */
function fakeNavigator(): { vibrate: ReturnType<typeof vi.fn>; audioSession: { type: string } } {
  return { vibrate: vi.fn(() => true), audioSession: { type: "auto" } };
}

describe("WebAudioAlarmPlayer", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    FakeAudioContext.instances = [];
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  /** A player on the fake context and navigator. */
  function makePlayer(nav: object = fakeNavigator()): WebAudioAlarmPlayer {
    return new WebAudioAlarmPlayer({ AudioContext: FakeAudioContext, nav });
  }

  it("creates no context before a touch, and is locked", () => {
    // GIVEN a player that was never unlocked
    const player = makePlayer();

    // THEN it created no context and cannot ring
    expect(FakeAudioContext.instances).toHaveLength(0);
    expect(player.isUnlocked()).toBe(false);
  });

  it("unlocks by creating the context once and resuming it, and asks to play over the silent switch", async () => {
    // GIVEN a player and a phone with an audio session
    const nav = fakeNavigator();
    const player = makePlayer(nav);

    // WHEN a touch unlocks it, twice
    player.unlock();
    player.unlock();
    await vi.advanceTimersByTimeAsync(0);

    // THEN there is one context, resumed each time, running, and the audio plays as media
    expect(FakeAudioContext.instances).toHaveLength(1);
    expect(FakeAudioContext.instances[0]!.resumes).toBe(2);
    expect(player.isUnlocked()).toBe(true);
    expect(nav.audioSession.type).toBe("playback");
  });

  it("works on a navigator without an audio session or a vibration", async () => {
    // GIVEN a navigator that has neither
    const player = makePlayer({});

    // WHEN it is unlocked and rings
    player.unlock();
    await vi.advanceTimersByTimeAsync(0);
    player.start();

    // THEN it beeps, and nothing throws
    expect(player.isUnlocked()).toBe(true);
    expect(FakeAudioContext.instances[0]!.oscillators).toHaveLength(1);
    player.stop();
  });

  it("stays locked when the context cannot be resumed, or does not exist", async () => {
    // GIVEN a context that fails to resume (the failure is logged)
    const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
    const failing = makePlayer();
    failing.unlock();
    FakeAudioContext.instances[0]!.failToResume = true;
    FakeAudioContext.instances[0]!.state = "suspended";

    // WHEN the touch comes again
    // THEN nothing throws and the player is locked
    expect(() => failing.unlock()).not.toThrow();
    await vi.advanceTimersByTimeAsync(0);
    expect(failing.isUnlocked()).toBe(false);
    expect(warn).toHaveBeenCalledWith("The audio context could not be resumed.", expect.any(DOMException));

    // GIVEN a browser without Web Audio
    const without = new WebAudioAlarmPlayer({ AudioContext: undefined, nav: {} });

    // WHEN it is unlocked
    // THEN nothing throws and it is locked
    expect(() => without.unlock()).not.toThrow();
    expect(without.isUnlocked()).toBe(false);
  });

  it("beeps at 880 Hz, 0.4 s on and 0.4 s off, until stopped", async () => {
    // GIVEN an unlocked player
    const player = makePlayer();
    player.unlock();
    await vi.advanceTimersByTimeAsync(0);
    const context = FakeAudioContext.instances[0]!;

    // WHEN it starts
    player.start();

    // THEN a beep of 0.4 s at 880 Hz begins at once, on the speakers
    expect(context.oscillators).toHaveLength(1);
    expect(context.oscillators[0]).toMatchObject({
      frequency: { value: 880 },
      connectedTo: context.destination,
      startedAt: 0,
      stoppedAt: 0.4,
    });

    // WHEN 0.8 s pass (the audio clock goes on with the time)
    context.currentTime = 0.8;
    vi.advanceTimersByTime(800);

    // THEN the next beep begins, 0.8 s after the first
    expect(context.oscillators).toHaveLength(2);
    expect(context.oscillators[1]).toMatchObject({ startedAt: 0, stoppedAt: 0.8 + 0.4 });

    // WHEN it is stopped, and the time goes on
    player.stop();
    vi.advanceTimersByTime(10_000);

    // THEN there is no further beep
    expect(context.oscillators).toHaveLength(2);
  });

  it("cuts the beep that sounds when it is stopped", async () => {
    // GIVEN a player that beeps (the beep lasts 0.4 s)
    const player = makePlayer();
    player.unlock();
    await vi.advanceTimersByTimeAsync(0);
    const context = FakeAudioContext.instances[0]!;
    player.start();
    const beep = context.oscillators[0]!;
    expect(beep.stopCalls).toEqual([0.4]);

    // WHEN it is stopped 0.2 s into the beep
    context.currentTime = 0.2;
    vi.advanceTimersByTime(200);
    player.stop();

    // THEN the beep is cut at once (a stop without a time), not left to sound until its end
    expect(beep.stopCalls).toEqual([0.4, undefined]);

    // WHEN it is stopped again, and rings again
    player.stop();
    player.start();

    // THEN the old beep is not touched again, and the new one has its own
    expect(beep.stopCalls).toEqual([0.4, undefined]);
    expect(context.oscillators).toHaveLength(2);
    expect(context.oscillators[1]!.stopCalls).toEqual([context.currentTime + 0.4]);
  });

  it("does not pile up beeps while the context is suspended", async () => {
    // GIVEN a player that was never unlocked
    const player = makePlayer();

    // WHEN it rings for 3 s
    player.start();
    vi.advanceTimersByTime(3_000);

    // THEN it created no context and no sound
    expect(FakeAudioContext.instances).toHaveLength(0);

    // GIVEN a context that exists but is suspended
    player.unlock();
    FakeAudioContext.instances[0]!.state = "suspended";
    FakeAudioContext.instances[0]!.failToResume = true;

    // WHEN it keeps ringing
    vi.advanceTimersByTime(3_000);

    // THEN it queued no beep: they would all sound together once the context runs
    expect(FakeAudioContext.instances[0]!.oscillators).toHaveLength(0);
    player.stop();
  });

  it("starts only once when asked twice, and vibrates by pattern until stopped", () => {
    // GIVEN a phone that vibrates
    const nav = fakeNavigator();
    const player = makePlayer(nav);

    // WHEN it starts twice
    player.start();
    player.start();

    // THEN it vibrated once, with the pattern 400 / 200 / 400
    expect(nav.vibrate).toHaveBeenCalledTimes(1);
    expect(nav.vibrate).toHaveBeenLastCalledWith([400, 200, 400]);

    // WHEN 5 s pass
    vi.advanceTimersByTime(5_000);

    // THEN the pattern was repeated (every 1.6 s: 1 s of pattern and a pause)
    expect(nav.vibrate).toHaveBeenCalledTimes(1 + 3);

    // WHEN it stops
    player.stop();

    // THEN the vibration is cancelled, and nothing repeats
    expect(nav.vibrate).toHaveBeenLastCalledWith(0);
    const calls = nav.vibrate.mock.calls.length;
    vi.advanceTimersByTime(10_000);
    expect(nav.vibrate).toHaveBeenCalledTimes(calls);
  });

  it("stop does nothing when it does not ring", () => {
    // GIVEN a player that does not ring
    const nav = fakeNavigator();
    const player = makePlayer(nav);

    // WHEN it is stopped
    player.stop();

    // THEN the vibration is not touched
    expect(nav.vibrate).not.toHaveBeenCalled();
  });
});

describe("installAudioUnlock", () => {
  it("unlocks the player at each touch, and stops when removed", () => {
    // GIVEN a player and a page that listens
    const player = { unlock: vi.fn() };
    const target = new EventTarget();
    const remove = installAudioUnlock(player, target);

    // WHEN a finger goes down, then up (a touch counts as a user activation at its `pointerup`)
    target.dispatchEvent(new Event("pointerdown"));
    target.dispatchEvent(new Event("pointerup"));

    // THEN the player was unlocked each time
    expect(player.unlock).toHaveBeenCalledTimes(2);

    // WHEN the listening is removed
    remove();
    target.dispatchEvent(new Event("pointerdown"));
    target.dispatchEvent(new Event("pointerup"));

    // THEN nothing more happens
    expect(player.unlock).toHaveBeenCalledTimes(2);
  });
});
