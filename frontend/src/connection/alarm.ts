import { DURABLE_CUT_MS } from "./diagnosis.ts";

/** What rings the alarm: a sound and a vibration that the controller starts and stops. */
export type AlarmPlayer = {
  /** Starts ringing (and goes on until `stop`). */
  start(): void;
  /** Stops ringing. */
  stop(): void;
  /** Whether the player can make a sound: the browser lets it only after a touch of the parent. */
  isUnlocked(): boolean;
};

/** What the monitor tells the alarm, every second. */
export type AlarmInput = {
  /** When the last message of the babyphone arrived (the clock of the phone, in ms), or `null` if none yet. */
  lastContactAt: number | null;
  /** Whether the babyphone was reached since the app opened: without it the app knows nothing of the babyphone. */
  reachedSinceOpening: boolean;
  /** Whether the babyphone was in service at its last message (`isInService`, whatever the mode). */
  inServiceAtLastContact: boolean;
  /** Whether the babyphone was in maintenance at its last message: an update that restarts the Pi is not a failure. */
  maintenanceAtLastContact: boolean;
  /** Whether the app is visible: nothing rings, nothing is shown, in the background. */
  visible: boolean;
  /** When the app last came to the front (ms): the time spent hidden does not count as a silence. */
  visibleSince: number;
};

/** What a screen reads of the alarm. */
export type AlarmSnapshot = {
  /** Whether the alarm rings now. */
  ringing: boolean;
  /** Whether the parent stopped it: it stays quiet until the babyphone speaks again. */
  silenced: boolean;
  /** Whether the player can make a sound. If not, the alarm can only be visual (an iPhone with no touch yet). */
  audioUnlocked: boolean;
};

/**
 * Decides when the alarm rings, and tells the player (no React).
 *
 * It rings when the babyphone, reached since the app opened and in service (not in maintenance) at its last message,
 * has said nothing for `DURABLE_CUT_MS` counted from the later of its last message and the last return of the app to
 * the front, while the app is visible. The cause does not matter: a device that lost its network rings too. A clock set
 * back does not delay it: the start of the silence moves with the clock.
 *
 * `stop` silences it until the babyphone speaks again (its last message changes), then it is armed again.
 *
 * `snapshot` and `subscribe` fit `useSyncExternalStore` (`useAlarm`): the snapshot is the same object until something
 * changes, and the listeners are told only then. `audioUnlocked` is read again at each `update`.
 */
export class AlarmController {
  readonly #player: AlarmPlayer;
  readonly #now: () => number;
  readonly #listeners = new Set<() => void>();
  /** Whether the conditions of the alarm are met now (the parent may have silenced it). */
  #due = false;
  /** Whether the player is ringing: the player is started and stopped once per ring, not at every tick. */
  #ringing = false;
  #silenced = false;
  /** The last message of the babyphone seen by the last `update`: `stop` silences until it changes. */
  #lastContactAt: number | null = null;
  /** The last return to the front seen by the last `update`. */
  #visibleSince: number | null = null;
  /** The start of the silence, never in the future: it moves with a clock that is set back. */
  #silentFrom = 0;
  /** The instant of the last `update`, to see that the clock was set back. */
  #updatedAt = 0;
  #silencedAtContact: number | null = null;
  #snapshot: AlarmSnapshot;

  // No parameter properties: `erasableSyntaxOnly` refuses them.
  constructor(player: AlarmPlayer, now: () => number) {
    this.#player = player;
    this.#now = now;
    this.#snapshot = { ringing: false, silenced: false, audioUnlocked: player.isUnlocked() };
  }

  /** Looks at what the monitor sees now, and starts or stops the player if the alarm begins or ends. */
  update(input: AlarmInput): void {
    const now = this.#now();
    if (input.lastContactAt !== this.#lastContactAt || input.visibleSince !== this.#visibleSince) {
      // The later of the two: a page that comes back after hours does not ring for the hours it was hidden. One of them
      // may date from before the clock was set back, and be in the future.
      this.#silentFrom = Math.min(now, Math.max(input.lastContactAt ?? 0, input.visibleSince));
    } else if (now < this.#updatedAt) {
      // The clock was set back: the silence that was already counted still counts.
      this.#silentFrom -= this.#updatedAt - now;
    }
    this.#updatedAt = now;
    this.#visibleSince = input.visibleSince;
    this.#lastContactAt = input.lastContactAt;
    if (this.#silenced && input.lastContactAt !== this.#silencedAtContact) {
      // The babyphone spoke again: the alarm is armed again.
      this.#silenced = false;
    }
    this.#due = this.#isDue(input, now);
    this.#apply();
  }

  /** Silences the alarm until the babyphone speaks again. It does nothing when the alarm does not ring. */
  stop(): void {
    if (!this.#ringing) {
      return;
    }
    this.#silenced = true;
    this.#silencedAtContact = this.#lastContactAt;
    this.#apply();
  }

  /** What the alarm is now. It is the same object until something changes. */
  snapshot(): AlarmSnapshot {
    return this.#snapshot;
  }

  /** Calls `listener` at each change of the snapshot; gives the function that stops it. */
  subscribe(listener: () => void): () => void {
    this.#listeners.add(listener);
    return () => {
      this.#listeners.delete(listener);
    };
  }

  #isDue(input: AlarmInput, now: number): boolean {
    if (
      !input.visible ||
      !input.reachedSinceOpening ||
      input.lastContactAt === null ||
      !input.inServiceAtLastContact ||
      input.maintenanceAtLastContact
    ) {
      return false;
    }
    return now - this.#silentFrom >= DURABLE_CUT_MS;
  }

  /** Brings the player and the snapshot in line with `#due` and `#silenced`. */
  #apply(): void {
    const ringing = this.#due && !this.#silenced;
    if (ringing && !this.#ringing) {
      this.#player.start();
    } else if (!ringing && this.#ringing) {
      this.#player.stop();
    }
    this.#ringing = ringing;
    this.#setSnapshot({ ringing, silenced: this.#silenced, audioUnlocked: this.#player.isUnlocked() });
  }

  #setSnapshot(next: AlarmSnapshot): void {
    const current = this.#snapshot;
    if (
      next.ringing === current.ringing &&
      next.silenced === current.silenced &&
      next.audioUnlocked === current.audioUnlocked
    ) {
      return;
    }
    this.#snapshot = next;
    for (const listener of [...this.#listeners]) {
      listener();
    }
  }
}
