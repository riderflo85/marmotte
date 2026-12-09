import type { AlarmPlayer } from "./alarm.ts";

/** The pitch of the beep of the alarm (Hz). */
const BEEP_FREQUENCY_HZ = 880;

/** How long the beep sounds (s); it is then silent as long: the beeps are `BEEP_PERIOD_MS` apart. */
const BEEP_ON_S = 0.4;

/** The time from the start of a beep to the start of the next (ms): 0.4 s of sound, 0.4 s of silence. */
const BEEP_PERIOD_MS = 800;

/** The pattern of the vibration (ms): 400 on, 200 off, 400 on. */
const VIBRATION_PATTERN_MS = [400, 200, 400];

/** The time from the start of a vibration to the start of the next (ms): the 1 s of the pattern, then a pause. */
const VIBRATION_PERIOD_MS = 1_600;

/**
 * The part of `OscillatorNode` that the player uses. `connect` is declared as a method taking `unknown`: the real node
 * takes an `AudioNode` (or an `AudioParam`), and a method parameter is compared both ways, so the real node fits.
 *
 * https://developer.mozilla.org/en-US/docs/Web/API/OscillatorNode
 */
export type OscillatorLike = {
  /** https://developer.mozilla.org/en-US/docs/Web/API/OscillatorNode/frequency */
  readonly frequency: { value: number };
  connect(destination: unknown): unknown;
  /** https://developer.mozilla.org/en-US/docs/Web/API/AudioScheduledSourceNode/start */
  start(when?: number): void;
  /** https://developer.mozilla.org/en-US/docs/Web/API/AudioScheduledSourceNode/stop */
  stop(when?: number): void;
};

/**
 * The part of `AudioContext` that the player uses, so that a test gives a fake.
 *
 * https://developer.mozilla.org/en-US/docs/Web/API/AudioContext
 */
export type AudioContextLike = {
  /** `"running"` when the context makes sound (`"suspended"` before a touch of the parent, `"interrupted"` on iOS). */
  readonly state: string;
  /** The clock of the audio, in s: it stops while the context is suspended. */
  readonly currentTime: number;
  /** The speakers. */
  readonly destination: unknown;
  /** https://developer.mozilla.org/en-US/docs/Web/API/AudioContext/resume */
  resume(): Promise<void>;
  createOscillator(): OscillatorLike;
};

/**
 * The part of `navigator` that the player uses: the vibration (absent on iPhone), and the audio session (Safari only).
 *
 * `audioSession` is not in the DOM types of TypeScript: it is typed here. On iOS, `type = "playback"` plays the audio as
 * media, which the silent switch of the phone does not mute.
 *
 * https://developer.mozilla.org/en-US/docs/Web/API/Navigator/vibrate
 * https://developer.mozilla.org/en-US/docs/Web/API/Navigator/audioSession
 * https://w3c.github.io/audio-session/
 */
export type AlarmNavigator = {
  vibrate?: (pattern: VibratePattern) => boolean;
  audioSession?: { type: string };
};

/** What a `WebAudioAlarmPlayer` takes from the outside: tests give their own context and navigator. */
export type WebAudioAlarmPlayerDeps = {
  /**
   * The constructor of the audio context. The browser's `AudioContext` by default (`undefined` says that there is none:
   * the player then stays locked).
   */
  AudioContext?: (new () => AudioContextLike) | undefined;
  /** The navigator (the browser's one by default). */
  nav?: AlarmNavigator;
};

/**
 * The alarm that rings on the watching device: beeps by Web Audio, and a vibration where the device has one.
 *
 * The browser lets a page make sound only after a touch of the parent: `unlock` (called at each touch by
 * `installAudioUnlock`) creates the audio context, or resumes it if the browser suspended it. The context is made
 * there and not before, and the player is silent until it runs (`isUnlocked`).
 *
 * https://developer.mozilla.org/en-US/docs/Web/API/Web_Audio_API
 * https://developer.mozilla.org/en-US/docs/Web/Media/Guides/Autoplay
 */
export class WebAudioAlarmPlayer implements AlarmPlayer {
  readonly #AudioContext: (new () => AudioContextLike) | undefined;
  readonly #nav: AlarmNavigator;
  #context: AudioContextLike | null = null;
  /** The timer of the beeps, or `null` when the player does not ring. */
  #beepTimer: ReturnType<typeof setInterval> | null = null;
  /** The timer of the vibration, or `null` when the player does not ring. */
  #vibrationTimer: ReturnType<typeof setInterval> | null = null;
  /** The beep that sounds or sounded last, which `stop` cuts at once instead of leaving it to its end. */
  #beepNode: OscillatorLike | null = null;

  // No parameter properties: `erasableSyntaxOnly` refuses them.
  constructor(deps: WebAudioAlarmPlayerDeps = {}) {
    // `"AudioContext" in deps`: a test may give `undefined` on purpose. `globalThis.AudioContext` is read here, not at
    // the import: an environment without Web Audio (a test, an old browser) must not fail before the player exists.
    this.#AudioContext = "AudioContext" in deps ? deps.AudioContext : globalThis.AudioContext;
    this.#nav = deps.nav ?? navigator;
  }

  /**
   * Makes the player able to ring: creates the audio context the first time, resumes it each time (the browser
   * suspends it, and iOS interrupts it for a call), and asks the audio session to play as media. It must run in a
   * touch of the parent. It never throws: a failure leaves the player locked.
   */
  unlock(): void {
    if (this.#context === null && this.#AudioContext !== undefined) {
      try {
        this.#context = new this.#AudioContext();
      } catch (error) {
        console.warn("The audio context could not be created.", error);
      }
    }
    // Only where the browser has it (Safari): assigning on another browser would add a useless property.
    if (this.#nav.audioSession) {
      this.#nav.audioSession.type = "playback";
    }
    this.#context?.resume().catch((error: unknown) => {
      console.warn("The audio context could not be resumed.", error);
    });
  }

  /** Whether the audio context runs: the player can then make sound. */
  isUnlocked(): boolean {
    return this.#context?.state === "running";
  }

  /** Starts the beeps and the vibration, and goes on until `stop`. Nothing happens if it already rings. */
  start(): void {
    if (this.#beepTimer !== null) {
      return;
    }
    this.#beep();
    this.#vibrate();
    // https://developer.mozilla.org/en-US/docs/Web/API/Window/setInterval
    this.#beepTimer = setInterval(() => this.#beep(), BEEP_PERIOD_MS);
    this.#vibrationTimer = setInterval(() => this.#vibrate(), VIBRATION_PERIOD_MS);
  }

  /** Stops the beeps (the one that sounds is cut at once) and cancels the vibration. Nothing happens if it does not ring. */
  stop(): void {
    if (this.#beepTimer === null) {
      return;
    }
    clearInterval(this.#beepTimer);
    this.#beepTimer = null;
    if (this.#vibrationTimer !== null) {
      clearInterval(this.#vibrationTimer);
      this.#vibrationTimer = null;
    }
    // Without a time, `stop` is immediate; on a beep that already ended it does nothing.
    this.#beepNode?.stop();
    this.#beepNode = null;
    // A pattern in progress is cancelled by a duration of 0.
    this.#nav.vibrate?.(0);
  }

  /**
   * One beep of `BEEP_ON_S` s. A context that does not run (no touch yet) makes none: the beeps would pile up and all
   * sound together once it runs.
   */
  #beep(): void {
    const context = this.#context;
    if (context === null || context.state !== "running") {
      return;
    }
    const oscillator = context.createOscillator();
    oscillator.frequency.value = BEEP_FREQUENCY_HZ;
    oscillator.connect(context.destination);
    oscillator.start();
    oscillator.stop(context.currentTime + BEEP_ON_S);
    this.#beepNode = oscillator;
  }

  #vibrate(): void {
    this.#nav.vibrate?.(VIBRATION_PATTERN_MS);
  }
}

/**
 * Unlocks the sound of the player at each touch of the parent, and gives the function that stops listening.
 *
 * A browser counts a touch as a user activation at `pointerup` (and `touchend`), not at `pointerdown` (which counts only
 * for a mouse): the player is unlocked at both, so that a mouse and a finger both work. It is unlocked at every touch,
 * not only the first: `unlock` is cheap, and it resumes a context that the system interrupted in the meantime.
 *
 * https://developer.mozilla.org/en-US/docs/Web/Security/User_activation
 * https://developer.mozilla.org/en-US/docs/Web/API/Element/pointerdown_event
 * https://developer.mozilla.org/en-US/docs/Web/API/Element/pointerup_event
 */
export function installAudioUnlock(
  player: Pick<WebAudioAlarmPlayer, "unlock">,
  target: EventTarget = window,
): () => void {
  const unlock = (): void => player.unlock();
  target.addEventListener("pointerdown", unlock);
  target.addEventListener("pointerup", unlock);
  return () => {
    target.removeEventListener("pointerdown", unlock);
    target.removeEventListener("pointerup", unlock);
  };
}
