/**
 * The part of `WakeLockSentinel` that the lock uses: the screen lock the browser gives.
 *
 * https://developer.mozilla.org/en-US/docs/Web/API/WakeLockSentinel
 */
export type WakeLockSentinelLike = {
  /** Whether the lock was released, by the page or by the browser. */
  readonly released: boolean;
  /** https://developer.mozilla.org/en-US/docs/Web/API/WakeLockSentinel/release */
  release(): Promise<void>;
  /** https://developer.mozilla.org/en-US/docs/Web/API/WakeLockSentinel/release_event */
  addEventListener(type: "release", listener: () => void): void;
};

/**
 * The part of `navigator` that the lock uses. `wakeLock` is missing where the browser has no Screen Wake Lock API.
 *
 * https://developer.mozilla.org/en-US/docs/Web/API/Screen_Wake_Lock_API
 * https://developer.mozilla.org/en-US/docs/Web/API/WakeLock/request
 */
export type WakeLockNavigator = {
  wakeLock?: { request(type: "screen"): Promise<WakeLockSentinelLike> };
};

/**
 * Keeps the screen on while it is wanted (while the live is shown), with the Screen Wake Lock API (no React).
 *
 * The browser refuses the lock to a page that is hidden, and lets it go by itself when the page is hidden: the lock is
 * asked for again when the page comes back to the front, as long as it is wanted. It never throws: a browser that
 * refuses (low battery) leaves the screen to its own timeout, and a browser without the API gets nothing.
 *
 * https://developer.mozilla.org/en-US/docs/Web/API/Document/visibilitychange_event
 */
export class ScreenWakeLock {
  readonly #nav: WakeLockNavigator;
  readonly #doc: Document;
  #wanted = false;
  /** The lock held, or `null`. */
  #sentinel: WakeLockSentinelLike | null = null;
  /** The request in progress, so that two asks do not make two locks. */
  #requesting: Promise<void> | null = null;
  // An arrow function: it is given to `addEventListener` and needs its object.
  readonly #onVisibilityChange = (): void => {
    void this.#acquire();
  };

  // No parameter properties: `erasableSyntaxOnly` refuses them.
  constructor(nav: WakeLockNavigator = navigator, doc: Document = document) {
    this.#nav = nav;
    this.#doc = doc;
  }

  /**
   * `true`: the screen must stay on, the lock is asked for now if the page is visible (and again at each return to the
   * front). `false`: the lock is released, and no longer asked for. It resolves once the lock is held or released.
   */
  async want(active: boolean): Promise<void> {
    if (this.#nav.wakeLock === undefined || active === this.#wanted) {
      return;
    }
    this.#wanted = active;
    if (active) {
      this.#doc.addEventListener("visibilitychange", this.#onVisibilityChange);
      await this.#acquire();
    } else {
      this.#doc.removeEventListener("visibilitychange", this.#onVisibilityChange);
      await this.#release();
    }
  }

  async #acquire(): Promise<void> {
    if (this.#requesting !== null) {
      await this.#requesting;
      return;
    }
    const wakeLock = this.#nav.wakeLock;
    const held = this.#sentinel !== null && !this.#sentinel.released;
    if (wakeLock === undefined || !this.#wanted || held || this.#doc.visibilityState !== "visible") {
      return;
    }
    this.#requesting = this.#request(wakeLock).finally(() => {
      this.#requesting = null;
    });
    await this.#requesting;
  }

  async #request(wakeLock: NonNullable<WakeLockNavigator["wakeLock"]>): Promise<void> {
    let sentinel: WakeLockSentinelLike;
    try {
      // https://developer.mozilla.org/en-US/docs/Web/API/WakeLock/request
      sentinel = await wakeLock.request("screen");
    } catch (error) {
      console.warn("The screen lock was refused.", error);
      return;
    }
    if (!this.#wanted) {
      // It was given up before the browser answered.
      await this.#letGo(sentinel);
      return;
    }
    this.#sentinel = sentinel;
    sentinel.addEventListener("release", () => {
      if (this.#sentinel === sentinel) {
        this.#sentinel = null;
      }
    });
  }

  async #release(): Promise<void> {
    const sentinel = this.#sentinel;
    this.#sentinel = null;
    if (sentinel !== null) {
      await this.#letGo(sentinel);
    }
  }

  /** Releases a lock. A failure is logged: the lock is gone either way, and nobody awaits the hook's calls. */
  async #letGo(sentinel: WakeLockSentinelLike): Promise<void> {
    try {
      // https://developer.mozilla.org/en-US/docs/Web/API/WakeLockSentinel/release
      await sentinel.release();
    } catch (error) {
      console.warn("The screen lock could not be released.", error);
    }
  }
}
