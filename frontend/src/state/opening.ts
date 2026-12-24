import type { QueryClient } from "@tanstack/react-query";

import { REQUEST_TIMEOUT_MS } from "../api/client.ts";
import type { StateOut } from "../api/generated";
import { getStateOptions } from "../api/generated/@tanstack/react-query.gen";
import { isWelcomeDone } from "../device/identity.ts";
import type { createAppRouter } from "../router.tsx";
import { isInService } from "./babyphone.ts";
import type { PairingStatus, PairingStore } from "./pairing.ts";

/**
 * How long the app must have been in the background, at least, for coming back to the front to count as an opening
 * (ms). An installed app often resumes where it was left instead of starting again, but for a parent, touching the icon
 * is opening the app. A quicker return (a message read in passing) leaves the screen as it is.
 */
export const REOPEN_AFTER_MS = 60_000;

/** The path of the live, which an opening never leaves: an alert that was touched shows the baby first. */
const LIVE_PATH = "/live";

/** The path of the first launch (the shell has no nav bar there, and no reminder of the notifications). */
export const WELCOME_PATH = "/welcome";

/** The path of the screen of a removed device (no nav bar there). */
export const UNPAIRED_PATH = "/unpaired";

/**
 * Where the opening of the app goes, by the rules of the design. First the pairing:
 * - unpaired: the screen that says so on a device paired before, the welcome otherwise, even from the live; nowhere from
 *   the welcome, where the parent is pairing the device.
 *
 * Then:
 * 1. on the live, nowhere (`null`): an alert that was touched shows the baby first, whatever the mode;
 * 2. the first launch is not over: the welcome (`null` if the app is already there);
 * 3. the babyphone is in service: the live;
 * 4. otherwise nowhere (`null`): the app stays on the state.
 *
 * `state` is `null` when the babyphone did not answer: it is not in service as far as the app knows.
 */
export function openingTarget(input: {
  path: string;
  welcomeDone: boolean;
  state: StateOut | null;
  pairing: PairingStatus;
  wasPaired: boolean;
}): "/welcome" | "/live" | "/unpaired" | null {
  if (input.pairing === "unpaired") {
    const target = input.wasPaired ? UNPAIRED_PATH : WELCOME_PATH;
    return input.path === WELCOME_PATH || input.path === target ? null : target;
  }
  const inService = input.state !== null && isInService(input.state);
  if (input.path === LIVE_PATH) {
    return null;
  }
  if (!input.welcomeDone) {
    return input.path === WELCOME_PATH ? null : WELCOME_PATH;
  }
  return inService ? LIVE_PATH : null;
}

/** What the opening needs of the router: where the app is, and a way to move it. */
type OpeningRouter = Pick<ReturnType<typeof createAppRouter>, "navigate" | "state">;

/** What the opening needs of the update of the app (`appUpdate`). */
type OpeningUpdate = {
  /** Whether a new version is installed and waits for a reload. */
  isWaiting(): boolean;
  /** Applies it: the page reloads. */
  apply(): Promise<void>;
};

/** What an `OpeningController` takes from the outside: the app gives its own parts, a test gives its own. */
export type OpeningDeps = {
  /** The router of the app: it is read for the address, and moved to the target. */
  router: OpeningRouter;
  /** The cache of the answers, which reads the state of the babyphone. */
  queryClient: QueryClient;
  /** The new version of the app that may wait. */
  appUpdate: OpeningUpdate;
  /** What the app knows of the pairing: a state that answers marks the device paired. */
  pairing: PairingStore;
  /** Sends the subscription of this device to the babyphone again: not waited for, its failure is only logged. */
  resend: () => Promise<void>;
  /**
   * The storage of the device, where the end of the first launch is kept. `null` where the browser refuses it: the
   * first launch then counts as over, since the app could not remember its end and would show the welcome again at each
   * opening.
   */
  storage: Storage | null;
  /** The clock of the phone in ms (`Date.now` by default). */
  now?: () => number;
};

/**
 * The opening of the app: what it does when the parent opens it, and where it sends the parent.
 *
 * An opening is a real launch, the end of the first launch, and a return to the front after more than
 * `REOPEN_AFTER_MS` in the background (`onVisibilityChange`). Going to `/` inside the app is not one: the parent chose
 * it, and nothing sends the parent to the live then.
 *
 * `open`:
 * 1. a new version that waits is applied first (the page reloads, and nothing else is done; if it cannot be applied,
 *    that is logged and the opening goes on);
 * 2. the subscription of this device goes to the babyphone again, without waiting (a push service may end it silently);
 * 3. the state is read, once at each opening (it renews the cookie of the device, and tells a removal), 8 s at most,
 *    no retry, an error counts as no state; it is waited for only where it decides something. Then `openingTarget` says
 *    where to go. If the parent moved while the state was read, the app stays where the parent went.
 *
 * Two openings that overlap (the launch and a return to the front) are one: the second call gets the run in progress.
 *
 * The opening moves the parent with `replace`: it is where the app begins, not a step the parent chose, and Back must
 * not return to the screen that the rule left (the welcome, above all).
 */
export class OpeningController {
  readonly #router: OpeningRouter;
  readonly #queryClient: QueryClient;
  readonly #appUpdate: OpeningUpdate;
  readonly #pairing: PairingStore;
  readonly #resend: () => Promise<void>;
  readonly #storage: Storage | null;
  readonly #now: () => number;
  /** The instant the app went to the background, or `null` while it is in front. */
  #hiddenAt: number | null = null;
  /** The opening in progress, or `null`: a second `open` while it runs gets it instead of starting another. */
  #running: Promise<void> | null = null;

  // No parameter properties: `erasableSyntaxOnly` refuses them.
  constructor(deps: OpeningDeps) {
    this.#router = deps.router;
    this.#queryClient = deps.queryClient;
    this.#appUpdate = deps.appUpdate;
    this.#pairing = deps.pairing;
    this.#resend = deps.resend;
    this.#storage = deps.storage;
    this.#now = deps.now ?? (() => Date.now());
  }

  /** Applies the rules of the opening: see the class. */
  open(): Promise<void> {
    this.#running ??= this.#run().finally(() => {
      this.#running = null;
    });
    return this.#running;
  }

  async #run(): Promise<void> {
    if (this.#appUpdate.isWaiting()) {
      try {
        await this.#appUpdate.apply();
        return;
      } catch (error) {
        // The page did not reload: the app is not stuck for that, it opens with the version it has.
        console.warn("The new version of the app could not be applied.", error);
      }
    }
    this.#sendSubscription();

    const path = this.#router.state.location.pathname;
    const welcomeDone = this.#storage === null || isWelcomeDone(this.#storage);
    // The state decides something only once the first launch is over, away from the live, on a device not known to be
    // removed: elsewhere the parent must not wait for a babyphone that may not answer.
    const waits = welcomeDone && path !== LIVE_PATH && this.#pairing.snapshot() !== "unpaired";
    const read = this.#readState();
    const state = waits ? await read : null;
    // The parent may have gone elsewhere while the state was read (up to 8 s): the rule was made for the screen the app
    // opened on, and it must not drag the parent away from the one they chose, or off the live they just reached.
    if (this.#router.state.location.pathname !== path) {
      return;
    }

    const pairing = this.#pairing.snapshot();
    let target: ReturnType<typeof openingTarget> | "/" = openingTarget({
      path,
      welcomeDone,
      state,
      pairing,
      wasPaired: this.#pairing.wasPaired(),
    });
    if (target === null && welcomeDone && path === WELCOME_PATH && pairing !== "unpaired") {
      // The first launch just ended and the babyphone is not in service: the state is the home of the app.
      target = "/";
    }
    if (target !== null) {
      // https://tanstack.com/router/latest/docs/framework/react/guide/navigation#navigate-options
      await this.#router.navigate({ to: target, replace: true });
    }
  }

  /** Sends the subscription of this device again, without waiting: nothing it does (or throws) stops the opening. */
  #sendSubscription(): void {
    const warn = (error: unknown): void => {
      console.warn("The subscription of this device could not be sent again.", error);
    };
    try {
      // Not waited for: the opening must not depend on a push service that may be slow or down.
      this.#resend().catch(warn);
    } catch (error) {
      warn(error);
    }
  }

  /**
   * Tells the opening that the app went to the background (`visible` false) or came back to the front (true). A return
   * after more than `REOPEN_AFTER_MS` counts as an opening.
   *
   * https://developer.mozilla.org/en-US/docs/Web/API/Document/visibilitychange_event
   */
  onVisibilityChange(visible: boolean): void {
    if (!visible) {
      this.#hiddenAt = this.#now();
      return;
    }
    const hiddenAt = this.#hiddenAt;
    this.#hiddenAt = null;
    if (hiddenAt !== null && this.#now() - hiddenAt > REOPEN_AFTER_MS) {
      this.open().catch((error: unknown) => {
        console.error("The opening of the app failed.", error);
      });
    }
  }

  /**
   * The state of the babyphone, read now (`GET /api/state`), or `null` when it did not come in `REQUEST_TIMEOUT_MS` or
   * failed. No retry (the app's default would double the wait): the cut shows at once, and the stream may bring the
   * state a moment later. A real answer of the babyphone is a real state, so it goes into the cache like the stream's.
   *
   * https://tanstack.com/query/latest/docs/reference/QueryClient#queryclientfetchquery
   */
  async #readState(): Promise<StateOut | null> {
    let timer: ReturnType<typeof setTimeout> | undefined;
    const timeout = new Promise<null>((resolve) => {
      timer = setTimeout(() => resolve(null), REQUEST_TIMEOUT_MS);
    });
    const before = this.#pairing.snapshot();
    const read = this.#queryClient
      .fetchQuery({ ...getStateOptions(), retry: false })
      .then((state) => {
        // Only if nothing changed meanwhile: an answer sent before a removal must not pair the device again.
        if (before !== "paired" && this.#pairing.snapshot() === before) {
          this.#pairing.markPaired();
        }
        return state;
      })
      .catch(() => null);
    try {
      return await Promise.race([read, timeout]);
    } finally {
      clearTimeout(timer);
    }
  }
}
