import type { QueryClient } from "@tanstack/react-query";

import type { StateOut } from "../api/generated";
import { getNestQueryKey, getStateQueryKey } from "../api/generated/@tanstack/react-query.gen";

/**
 * How long the stream may stay without a message before the babyphone counts as silent: it sends one at least every
 * 15 s, so 20 s without any means the connection is dead or the babyphone does not answer.
 */
export const SSE_SILENCE_MS = 20_000;

/** The address of the stream of states of the babyphone (`GET /api/state/events`, same origin). */
const STREAM_URL = "/api/state/events";

/** How often the silence is checked: a silence is told at most this late. */
const SILENCE_CHECK_MS = 1_000;

/**
 * How long a source that the browser closed for good (`readyState` 2: the web service answered 502 to the stream)
 * waits, counted from its opening, before the stream opens a new one: a web service that restarts gets a moment, and a
 * web service that stays down is not asked more than every 3 s.
 */
export const CLOSED_RETRY_MS = 3_000;

/**
 * The `readyState` of an `EventSource` that is closed: the browser does not connect it again by itself.
 *
 * https://developer.mozilla.org/en-US/docs/Web/API/EventSource/readyState
 */
const EVENT_SOURCE_CLOSED = 2;

/**
 * How far the clock may be from the last silence check (1 s earlier) before the stream no longer trusts what it
 * counted: a page that was frozen (phone locked, tab hidden) wakes up with its timer firing before the app knows it came
 * back to the front, and the time it slept through is not a silence of the babyphone. The check then does what
 * `restartSilenceClock` does. A clock set back counts too: the time it measures can no longer be compared.
 */
export const SUSPENDED_GAP_MS = 5_000;

/**
 * Where the stream stands:
 * - `connecting`: no message since it opened, or since the silence clock restarted;
 * - `live`: a message came less than `SSE_SILENCE_MS` ago;
 * - `silent`: nothing for `SSE_SILENCE_MS`, the babyphone does not answer (the stream keeps trying with a new source).
 */
export type StreamStatus = "connecting" | "live" | "silent";

/** What the app knows of its connection to the babyphone, at one moment. */
export type StreamSnapshot = {
  /** Where the stream stands. */
  status: StreamStatus;
  /** When the last valid message arrived (the clock of the phone, in ms), or `null` if none yet since the start. */
  lastMessageAt: number | null;
  /** Whether at least one message arrived since the start: the babyphone was reached once. */
  reachedSinceOpening: boolean;
};

/**
 * Whether the app is waiting again for a message after it had some: the silence clock restarted (the app came back to
 * the front) and nothing came yet. The state on the screen is the one of the last message, possibly hours old, and
 * "Reconnexion…" says it until the first message. Not at the launch (`lastMessageAt` is `null`): the state was just
 * read.
 */
export function isReconnecting(snapshot: StreamSnapshot): boolean {
  return snapshot.status === "connecting" && snapshot.lastMessageAt !== null;
}

/**
 * Whether the state that the screens show may be an old one: the babyphone is silent, or the app is reconnecting. The
 * screens grey it (and the state screen gives its age) instead of showing it as fresh.
 */
export function isOldState(snapshot: StreamSnapshot): boolean {
  return snapshot.status === "silent" || isReconnecting(snapshot);
}

/**
 * The part of `EventSource` that the stream uses, so that a test gives a fake.
 *
 * There is no `error` listener: after a cut the browser connects again by itself (`readyState` goes back to
 * `CONNECTING`); after a failure it does not recover from (`CLOSED`, which nginx causes with a 502), the silence check
 * (`CLOSED_RETRY_MS`) or `restartSilenceClock` opens a new source.
 *
 * https://developer.mozilla.org/en-US/docs/Web/API/EventSource
 * https://developer.mozilla.org/en-US/docs/Web/API/EventSource/error_event
 */
export type EventSourceLike = {
  /**
   * 0 while it connects (or connects again), 1 open, 2 closed for good.
   *
   * https://developer.mozilla.org/en-US/docs/Web/API/EventSource/readyState
   */
  readonly readyState: number;
  /** https://developer.mozilla.org/en-US/docs/Web/API/EventSource/close */
  close(): void;
  /** https://developer.mozilla.org/en-US/docs/Web/API/EventSource/message_event */
  addEventListener(type: "message", listener: (event: MessageEvent) => void): void;
};

/** What a `StateStream` takes from the outside: tests give their own source and clock. */
export type StateStreamDeps = {
  /** Opens an `EventSource` on an address (the browser's one by default). */
  createEventSource?: (url: string) => EventSourceLike;
  /** The clock of the phone in ms (`Date.now` by default). */
  now?: () => number;
  /**
   * Reads `GET /api/state` before a source closed for good is replaced: `EventSource` does not tell the status, and a
   * device that was removed must not connect again (the read hears the `not_paired` and the stream is stopped).
   */
  checkPairing?: () => Promise<void>;
};

/** Reads a message as a state: `null` if it is not a JSON object. */
function parseState(data: unknown): StateOut | null {
  if (typeof data !== "string") {
    return null;
  }
  try {
    const parsed: unknown = JSON.parse(data);
    return typeof parsed === "object" && parsed !== null && !Array.isArray(parsed) ? (parsed as StateOut) : null;
  } catch {
    return null;
  }
}

/**
 * Follows the state of the babyphone in real time (no React): it reads the stream of states, writes each one into the
 * cache of the answers, and watches the silence.
 *
 * The babyphone sends a state at the connection, at each change and at least every 15 s. The stream writes each into the
 * cache, where the screens read it with `useQuery`. When nothing arrives for `SSE_SILENCE_MS`, it is `silent`: the
 * `EventSource` of a connection that died without closing (the babyphone unplugged) never notices, so the stream closes
 * its source and opens a new one, and does so again every `SSE_SILENCE_MS` until a message arrives. A source that the
 * browser closed for good (nginx answers 502 while the web service is stopped) is replaced after `CLOSED_RETRY_MS`,
 * without touching the status: the silence is still counted from the last message. `checkPairing` is asked first.
 *
 * Its `snapshot` and `subscribe` fit `useSyncExternalStore` (`useStreamSnapshot`).
 */
export class StateStream {
  readonly #queryClient: QueryClient;
  readonly #createEventSource: (url: string) => EventSourceLike;
  readonly #now: () => number;
  readonly #checkPairing: () => Promise<void>;
  /** Whether `#checkPairing` is under way: one at a time. */
  #checking = false;
  readonly #listeners = new Set<() => void>();
  /** The source that is open, or `null` when the stream is stopped. */
  #source: EventSourceLike | null = null;
  /** The timer of the silence check, or `null` when the stream is stopped. */
  #timer: ReturnType<typeof setInterval> | null = null;
  /** The instant the silence is counted from: the last message, the last restart of the clock, or the last new source. */
  #silenceFrom = 0;
  /** The instant the current source was opened, for `CLOSED_RETRY_MS`. */
  #openedAt = 0;
  /** The instant of the last silence check, to see that the timer slept (`SUSPENDED_GAP_MS`). */
  #lastCheckAt = 0;
  #snapshot: StreamSnapshot = { status: "connecting", lastMessageAt: null, reachedSinceOpening: false };

  // No parameter properties: `erasableSyntaxOnly` refuses them.
  constructor(queryClient: QueryClient, deps: StateStreamDeps = {}) {
    this.#queryClient = queryClient;
    // https://developer.mozilla.org/en-US/docs/Web/API/EventSource/EventSource
    this.#createEventSource = deps.createEventSource ?? ((url) => new EventSource(url));
    this.#now = deps.now ?? (() => Date.now());
    this.#checkPairing = deps.checkPairing ?? (() => Promise.resolve());
  }

  /** Opens the stream and starts to watch the silence. Nothing happens if it is already started. */
  start(): void {
    if (this.#timer !== null) {
      return;
    }
    this.#setSnapshot({ status: "connecting", lastMessageAt: null, reachedSinceOpening: false });
    this.#silenceFrom = this.#now();
    this.#lastCheckAt = this.#silenceFrom;
    this.#open();
    // https://developer.mozilla.org/en-US/docs/Web/API/Window/setInterval
    this.#timer = setInterval(() => this.#checkSilence(), SILENCE_CHECK_MS);
  }

  /** Closes the source and stops the silence check. The snapshot keeps what it was. */
  stop(): void {
    if (this.#timer !== null) {
      clearInterval(this.#timer);
      this.#timer = null;
    }
    this.#closeSource();
  }

  /**
   * Counts the silence again from now, and waits for a message: the status goes back to `connecting`. What is known of
   * the babyphone (`lastMessageAt`, `reachedSinceOpening`) stays. It does nothing if the stream is not started.
   *
   * It always closes the current source and opens a new one, even if the source looks open. The babyphone sends a state
   * as soon as a connection opens, so the stream is `live` again within a second, instead of after the next keep-alive
   * (up to 15 s); and a source that the system killed without telling (iOS does it while a page is hidden) is replaced
   * too, which an `EventSource` that still says it is open would never notice.
   *
   * The app calls it when it comes back to the front: the time it spent hidden must not count as a silence.
   */
  restartSilenceClock(): void {
    if (this.#timer === null) {
      return;
    }
    this.#reopen(this.#now());
  }

  /** What the stream knows now. It is the same object until something changes. */
  snapshot(): StreamSnapshot {
    return this.#snapshot;
  }

  /** Calls `listener` at each change of the snapshot; gives the function that stops it. */
  subscribe(listener: () => void): () => void {
    this.#listeners.add(listener);
    return () => {
      this.#listeners.delete(listener);
    };
  }

  #open(): void {
    const source = this.#createEventSource(STREAM_URL);
    this.#source = source;
    this.#openedAt = this.#now();
    source.addEventListener("message", (event) => {
      // A source that was replaced may still deliver what it had in flight: only the current one counts.
      if (source === this.#source) {
        this.#receive(event.data);
      }
    });
  }

  #closeSource(): void {
    this.#source?.close();
    this.#source = null;
  }

  #receive(data: unknown): void {
    const state = parseState(data);
    if (state === null) {
      // Not a sign of life either: the silence keeps counting.
      console.warn("The stream of the babyphone sent a message that is not a state: ignored.");
      return;
    }
    const now = this.#now();
    // The state goes into the cache with the time it arrived: `dataUpdatedAt` (`receivedAt`) is what the countdowns
    // start from.
    // https://tanstack.com/query/latest/docs/reference/QueryClient#setquerydata
    const before = this.#queryClient.getQueryData<StateOut>(getStateQueryKey());
    this.#queryClient.setQueryData(getStateQueryKey(), state, { updatedAt: now });
    // The nest says which device this is and who is who: it is read again when a device joins or leaves.
    const devices = (of: StateOut): string => String(of.recipients?.map((phone) => phone.id));
    if (before !== undefined && devices(before) !== devices(state)) {
      // https://tanstack.com/query/latest/docs/framework/react/guides/query-invalidation
      void this.#queryClient.invalidateQueries({ queryKey: getNestQueryKey() });
    }
    this.#silenceFrom = now;
    this.#setSnapshot({ status: "live", lastMessageAt: now, reachedSinceOpening: true });
  }

  /**
   * Counts the silence from `now` on a new source, and waits for its first message. `now` is also the last check: the
   * timer that fires next must not see the freeze again and reopen a second time.
   */
  #reopen(now: number): void {
    this.#silenceFrom = now;
    this.#lastCheckAt = now;
    this.#closeSource();
    this.#open();
    this.#setSnapshot({ ...this.#snapshot, status: "connecting" });
  }

  #checkSilence(): void {
    const now = this.#now();
    const sinceLastCheck = now - this.#lastCheckAt;
    this.#lastCheckAt = now;
    if (Math.abs(sinceLastCheck) > SUSPENDED_GAP_MS) {
      // The page slept (or the clock jumped): what was counted says nothing about the babyphone.
      this.#reopen(now);
      return;
    }
    if (now - this.#silenceFrom < SSE_SILENCE_MS) {
      // A source the browser gave up on never connects again by itself, and a source in `CONNECTING` is left to the
      // browser. The new source touches neither the silence clock nor the status: the silence still counts from the
      // last message.
      if (this.#source?.readyState === EVENT_SOURCE_CLOSED && now - this.#openedAt >= CLOSED_RETRY_MS) {
        void this.#replaceClosed(this.#source);
      }
      return;
    }
    this.#silenceFrom = now;
    this.#closeSource();
    this.#open();
    this.#setSnapshot({ ...this.#snapshot, status: "silent" });
  }

  /** Replaces a source closed for good, unless the pairing read stopped the stream or another one took its place. */
  async #replaceClosed(closed: EventSourceLike): Promise<void> {
    if (this.#checking) {
      return;
    }
    this.#checking = true;
    try {
      await this.#checkPairing();
    } catch {
      // No answer, or a refusal that is not a removal: the new source will tell.
    }
    this.#checking = false;
    if (this.#source === closed) {
      this.#open();
    }
  }

  #setSnapshot(next: StreamSnapshot): void {
    const current = this.#snapshot;
    if (
      next.status === current.status &&
      next.lastMessageAt === current.lastMessageAt &&
      next.reachedSinceOpening === current.reachedSinceOpening
    ) {
      return;
    }
    this.#snapshot = next;
    for (const listener of [...this.#listeners]) {
      listener();
    }
  }
}
