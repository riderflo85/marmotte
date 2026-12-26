/**
 * How long the counter of what the live receives may stay still before the live counts as frozen: a camera sends 25
 * images a second and the sound never stops, so 3 s without anything new means the connection carries nothing.
 */
export const FROZEN_MS = 3_000;

/** How often the counter is read. */
const READ_EVERY_MS = 1_000;

/** What a live receives: the image or the sound. */
export type MediaKind = "video" | "audio";

/**
 * Reads what the connection has received so far of one kind: the frames decoded of the image (the frames received if
 * the browser does not give the decoded ones), or the bytes received of the sound. The number only grows while the
 * babyphone sends.
 *
 * It is `null` when the statistics give no number: no `inbound-rtp` entry of that kind yet, or a browser that leaves
 * the field out. `null` is not 0: a connection that cannot be measured is neither frozen nor receiving, and a watch
 * must not take it for an image that stopped.
 *
 * The statistics of the connection list each stream that comes in as an `inbound-rtp` entry; when the source restarts a
 * new stream comes, so the entries of the kind are added up.
 *
 * https://developer.mozilla.org/en-US/docs/Web/API/RTCPeerConnection/getStats
 * https://developer.mozilla.org/en-US/docs/Web/API/RTCInboundRtpStreamStats
 * https://developer.mozilla.org/en-US/docs/Web/API/RTCInboundRtpStreamStats/framesDecoded
 * https://developer.mozilla.org/en-US/docs/Web/API/RTCInboundRtpStreamStats/framesReceived
 * https://developer.mozilla.org/en-US/docs/Web/API/RTCInboundRtpStreamStats/bytesReceived
 */
export async function readReceivedCounter(pc: RTCPeerConnection, kind: MediaKind): Promise<number | null> {
  const report = await pc.getStats();
  let total: number | null = null;
  report.forEach((stat: RTCStats) => {
    if (stat.type !== "inbound-rtp") {
      return;
    }
    const inbound = stat as RTCInboundRtpStreamStats;
    if (inbound.kind !== kind) {
      return;
    }
    const value = kind === "video" ? (inbound.framesDecoded ?? inbound.framesReceived) : inbound.bytesReceived;
    if (typeof value === "number") {
      total = (total ?? 0) + value;
    }
  });
  return total;
}

/**
 * Watches a counter that must keep growing (no React): it reads it once a second, and calls `onFrozen` when it has not
 * changed for `FROZEN_MS`, counted from the last change, or from `start()` if it never changed. The live uses it for
 * the image that stops while the connection looks fine (`readReceivedCounter`).
 *
 * `onFrozen` is called once for a freeze: if the counter moves again and stops once more, it is called again.
 *
 * Before the first number, a read that gives `null` (the counter cannot be read: no statistics, a field the browser
 * leaves out, a connection that is closed) or that does not answer tells nothing: it is never a freeze, and the count
 * starts at the first number. After the first number, such a read is not a change: the count goes on, otherwise the image
 * could stay still with no word. A read that answers after `stop()` is dropped.
 */
export class ProgressWatch {
  readonly #read: () => Promise<number | null>;
  readonly #onFrozen: () => void;
  readonly #now: () => number;
  /** The timer of the reads, or `null` when the watch is stopped. */
  #timer: ReturnType<typeof setInterval> | null = null;
  /** Counts the starts: a read that began before a stop knows by this number that its answer is too late. */
  #run = 0;
  /** Whether a read is waiting for its answer: a slow one is not doubled by the next tick. */
  #reading = false;
  /** The last number read, or `null` before the first one, which only sets the point to compare with. */
  #last: number | null = null;
  /** The instant of the last change of the counter, or of the start; `null` after a read with no number yet. */
  #changedAt: number | null = 0;
  /** Whether `onFrozen` was called for the freeze under way. */
  #called = false;

  // No parameter properties: `erasableSyntaxOnly` refuses them.
  constructor(read: () => Promise<number | null>, onFrozen: () => void, now: () => number) {
    this.#read = read;
    this.#onFrozen = onFrozen;
    this.#now = now;
  }

  /** Starts to read, from a clean count. Nothing happens if it is already started. */
  start(): void {
    if (this.#timer !== null) {
      return;
    }
    this.#run += 1;
    this.#reading = false;
    this.#last = null;
    this.#changedAt = this.#now();
    this.#called = false;
    const run = this.#run;
    // https://developer.mozilla.org/en-US/docs/Web/API/Window/setInterval
    this.#timer = setInterval(() => void this.#tick(run), READ_EVERY_MS);
  }

  /** Stops to read. A read that is still waiting for its answer is dropped. */
  stop(): void {
    if (this.#timer !== null) {
      clearInterval(this.#timer);
      this.#timer = null;
    }
    this.#run += 1;
  }

  async #tick(run: number): Promise<void> {
    // A read that does not answer is not doubled, and does not stop the count either.
    if (!this.#reading) {
      this.#reading = true;
      let value: number | null;
      try {
        value = await this.#read();
      } catch {
        // The connection cannot be read (it is closed).
        value = null;
      }
      if (run !== this.#run) {
        return;
      }
      this.#reading = false;
      if (value !== null && value !== this.#last) {
        // The first number, if it comes at the first read, counts from the start.
        this.#changedAt = this.#last === null ? (this.#changedAt ?? this.#now()) : this.#now();
        this.#last = value;
        this.#called = false;
      } else if (this.#last === null) {
        // No number yet: the count starts at the first one.
        this.#changedAt = null;
      }
    }
    if (
      !this.#called &&
      this.#last !== null &&
      this.#changedAt !== null &&
      this.#now() - this.#changedAt >= FROZEN_MS
    ) {
      this.#called = true;
      this.#onFrozen();
    }
  }
}
