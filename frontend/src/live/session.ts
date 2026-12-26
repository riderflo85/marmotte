import { fetchWithTimeout, isNotPaired, OFFER_TIMEOUT_MS } from "../api/client.ts";
import { postOffer } from "../api/generated";
import { type LiveTrouble, steadyNow } from "../connection/diagnosis.ts";
import { type MediaKind, ProgressWatch, readReceivedCounter } from "./progress.ts";

/**
 * How long the live waits between two tries when it cannot be had. The first try after a loss comes at once: the
 * connection that carried the live may simply have dropped.
 */
export const LIVE_RETRY_MS = 5_000;

/**
 * How long the live waits before it tries again after a first answer without video. Longer than `#killtimeout` of
 * go2rtc: a parent who closes the live and opens it at once finds the camera still taken, and the camera is free again
 * 1.5 s later (camera on demand).
 */
export const NO_VIDEO_RETRY_DELAY_MS = 1_500;

/**
 * How long the live waits for the end of the ICE gathering before it posts its offer as it is. The relay does not
 * trickle candidates, so the offer goes whole; with no ICE server the gathering ends at once (host candidates only),
 * and this cap only keeps a stuck browser from waiting forever.
 */
export const ICE_GATHERING_MAX_MS = 2_000;

/**
 * How long a try may go without receiving anything after its answer was applied (no `playing`, no `audio-only`) before
 * it counts as `broken`: the connection is closed and a new try follows, as for a connection that `failed`. Without
 * it, a connection stuck in `new` or `connecting` would leave a black screen with no word until the browser gives up,
 * which may never happen. The first image took 0.45 s on Safari and 2.12 s on Chrome (lot 5): 10 s leaves a wide
 * margin. Only this delay judges a try that received nothing yet: `frozen` is for an image that stopped after it came.
 */
export const FIRST_DATA_TIMEOUT_MS = 10_000;

/**
 * Where the live stands:
 * - `idle`: never opened;
 * - `connecting`: opening, nothing received yet (also during the 1.5 s wait of a camera that was not ready);
 * - `playing`: the image arrives (the stream holds the image and the sound);
 * - `audio-only`: the camera is down, only the sound arrives (the stream holds the sound tracks alone);
 * - `retrying`: the live was lost or could not be opened, and tries again (`trouble` says why);
 * - `closed`: closed by the app.
 *
 * `playing` and `audio-only` mean that something was received, so that a trouble that began stays until it is true.
 */
export type LiveStatus = "idle" | "connecting" | "playing" | "audio-only" | "retrying" | "closed";

/** What the live is at one moment: what a screen shows. */
export type LiveSnapshot = {
  /** Where the live stands. */
  status: LiveStatus;
  /**
   * What the video element plays: the same stream from `open()` to `close()`, through the retries (the tracks of each
   * connection come and go in it). `null` when the session is `idle` or `closed`.
   */
  stream: MediaStream | null;
  /** What is wrong: the live cannot be had (`broken`), or the image stopped (`frozen`). `none` unless `retrying`. */
  trouble: LiveTrouble;
  /** When the trouble began (`steadyNow`, in ms), or `null`. It stays the same through the retries. */
  troubleSince: number | null;
};

/** What a `LiveSession` takes from the outside: tests give their own connection, relay and clock. */
export type LiveDeps = {
  /** Makes a connection (the browser's one by default). */
  createPeerConnection: (config: RTCConfiguration) => RTCPeerConnection;
  /** Sends the offer to the relay of the babyphone and gives its answer. It fails if the relay does not answer well. */
  postOffer: (sdp: string) => Promise<{ sdp: string; video: boolean }>;
  /** Reads what a connection received of one kind, `null` if it cannot be told (`readReceivedCounter` by default). */
  readCounter?: (pc: RTCPeerConnection, kind: MediaKind) => Promise<number | null>;
  /** The clock in ms (`steadyNow` by default: the time of the device may be set back). */
  now?: () => number;
  /** Makes the stream the video element plays (the browser's `MediaStream` by default). */
  createStream?: () => MediaStream;
};

/**
 * What the app uses: the connection and the stream of the browser, and the relay of the babyphone, through the
 * generated client. The offer has its own `fetch`: the relay answers once go2rtc has answered, which can take longer
 * than the other requests (`OFFER_TIMEOUT_MS`).
 */
export function defaultLiveDeps(): Required<LiveDeps> {
  return {
    // https://developer.mozilla.org/en-US/docs/Web/API/RTCPeerConnection/RTCPeerConnection
    createPeerConnection: (config) => new RTCPeerConnection(config),
    postOffer: async (sdp) => {
      const { data } = await postOffer({
        body: { sdp },
        fetch: fetchWithTimeout(OFFER_TIMEOUT_MS),
        throwOnError: true,
      });
      // A server that is not the relay (the page of the app behind a proxy) may answer 200 with something else: a
      // missing `video` must not be read as a camera that is down.
      if (typeof data?.sdp !== "string" || typeof data.video !== "boolean") {
        throw new Error("The answer is not the one of the relay of the live.");
      }
      return { sdp: data.sdp, video: data.video };
    },
    readCounter: readReceivedCounter,
    now: steadyNow,
    // https://developer.mozilla.org/en-US/docs/Web/API/MediaStream/MediaStream
    createStream: () => new MediaStream(),
  };
}

/**
 * Opens the live of the babyphone (no React): the image and the sound of the camera, with the rules of the relay.
 *
 * Each try makes a new `RTCPeerConnection` and a new offer: the relay posts an offer to go2rtc once, and go2rtc loses
 * the live of a browser whose offer came twice, so the same offer never goes twice. The answer says whether the camera
 * sends video (`video`), and it is read before it is applied, since applying it brings the tracks:
 * - a first answer without video may only mean that the camera is not free yet: the connection is closed, and after
 *   `NO_VIDEO_RETRY_DELAY_MS` a new try is made, once. That is not a trouble;
 * - a second one means the camera is down: the live goes on with the sound alone, and only the sound tracks are put in
 *   the stream (Safari plays no sound from a stream that holds a video track that never gets an image).
 *
 * The live is lost when the offer fails (the relay refuses, does not answer, the answer cannot be applied), when the
 * connection `failed`, when nothing arrives within `FIRST_DATA_TIMEOUT_MS` of the answer (`broken`), or when what it
 * receives stops after it came (`frozen`: `ProgressWatch` on the frames of the image, or on the bytes of the sound when
 * there is no image). The session then is `retrying`, with the `trouble` and when it began, and tries again at once,
 * and then every `LIVE_RETRY_MS`. The trouble stays until something is received again.
 *
 * Everything that waits (the gathering of the candidates, the pauses, the answer of the relay) is dropped by `close()`:
 * an answer that arrives after a `close()`, or after a newer try began, is ignored and its connection closed, so that
 * two live connections never exist together.
 *
 * Its `snapshot` and `subscribe` fit `useSyncExternalStore`. `open()` must be called by a touch of the user (a browser
 * plays the sound only after a gesture): the stream exists at once, for the video element to play it.
 */
export class LiveSession {
  readonly #createPeerConnection: LiveDeps["createPeerConnection"];
  readonly #postOffer: LiveDeps["postOffer"];
  readonly #readCounter: NonNullable<LiveDeps["readCounter"]>;
  readonly #now: () => number;
  readonly #createStream: () => MediaStream;
  readonly #listeners = new Set<() => void>();
  #snapshot: LiveSnapshot = { status: "idle", stream: null, trouble: "none", troubleSince: null };
  /**
   * The number of the try that is current. A try that finds another number after an `await` was replaced or closed:
   * its result is dropped. It grows at each new try and at each close.
   */
  #generation = 0;
  /** The stream of the live in progress, or `null` when it is `idle` or `closed`. */
  #stream: MediaStream | null = null;
  /** The connection of the current try, or `null`. */
  #pc: RTCPeerConnection | null = null;
  /** Whether the answer of the current try promised video: read before it is applied. */
  #withVideo = true;
  /** What the current try receives, once its answer was applied (`null` before). */
  #media: MediaKind | null = null;
  /** The tracks the current connection delivered, the ones left aside included: `close()` stops them all. */
  #received: MediaStreamTrack[] = [];
  /** The tracks of the current connection that are in the stream. */
  #attached: MediaStreamTrack[] = [];
  /** The watch of what the current connection receives, or `null`. */
  #watch: ProgressWatch | null = null;
  /** What drops each wait that is under way (a pause, the gathering of the candidates, the wait for the first data). */
  readonly #cancels = new Set<() => void>();
  /** Drops the wait for the first data of the current try, or `null` when it is not under way. */
  #cancelFirstData: (() => void) | null = null;
  /** Whether the current try received something: from then on, and only then, a counter that stops is a freeze. */
  #dataSeen = false;

  // No parameter properties: `erasableSyntaxOnly` refuses them.
  constructor(deps: LiveDeps) {
    const defaults = defaultLiveDeps();
    // `??` and not a spread: a dependency given as `undefined` takes the default, it does not erase it.
    this.#createPeerConnection = deps.createPeerConnection ?? defaults.createPeerConnection;
    this.#postOffer = deps.postOffer ?? defaults.postOffer;
    this.#readCounter = deps.readCounter ?? defaults.readCounter;
    this.#now = deps.now ?? defaults.now;
    this.#createStream = deps.createStream ?? defaults.createStream;
  }

  /**
   * Opens the live: the session is `connecting` at once, with its stream. Nothing happens if it is already open (it
   * opens again after a `close()`).
   */
  open(): void {
    const { status } = this.#snapshot;
    if (status !== "idle" && status !== "closed") {
      return;
    }
    this.#stream = this.#createStream();
    const generation = this.#generation;
    this.#setSnapshot({ status: "connecting", stream: this.#stream, trouble: "none", troubleSince: null });
    if (generation !== this.#generation) {
      // A listener closed the live while it was told: it is obeyed.
      return;
    }
    this.#begin(true);
  }

  /**
   * Closes the live: the tracks are stopped, the connection is closed, every wait is dropped. Nothing happens if the
   * session is `idle` or `closed`.
   */
  close(): void {
    const { status } = this.#snapshot;
    if (status === "idle" || status === "closed") {
      return;
    }
    this.#teardown();
    this.#stream = null;
    this.#setSnapshot({ status: "closed", stream: null, trouble: "none", troubleSince: null });
  }

  /**
   * The camera works again (the state of the babyphone says so): a live that is `audio-only` opens a fresh session, to
   * find the image again, and may retry once if the camera is not ready. In any other status it does nothing.
   */
  cameraIsBack(): void {
    if (this.#snapshot.status !== "audio-only") {
      return;
    }
    const generation = this.#generation;
    this.#setSnapshot({ ...this.#snapshot, status: "connecting" });
    if (generation !== this.#generation) {
      // A listener closed the live while it was told: it is obeyed.
      return;
    }
    this.#begin(true);
  }

  /** What the live is now. It is the same object until something changes. */
  snapshot(): LiveSnapshot {
    return this.#snapshot;
  }

  /** Calls `listener` at each change of the snapshot; gives the function that stops it. */
  subscribe(listener: () => void): () => void {
    this.#listeners.add(listener);
    return () => {
      this.#listeners.delete(listener);
    };
  }

  /** Drops what the live in progress holds, then starts a try. */
  #begin(mayRetryWithoutVideo: boolean): void {
    this.#teardown();
    // `#attempt` never rejects: it ends every failure in `#fail`.
    void this.#attempt(this.#generation, mayRetryWithoutVideo);
  }

  /**
   * One try: a new connection, a complete offer, the answer of the relay applied.
   *
   * A step that fails ends the try in `#fail` (`broken`); a step that comes back after the try was replaced or closed
   * drops its result: the connection of that try was already closed by whoever replaced it.
   */
  async #attempt(generation: number, mayRetryWithoutVideo: boolean): Promise<void> {
    let connection: RTCPeerConnection | null = null;
    try {
      connection = this.#createPeerConnection({ iceServers: [] });
      const pc = connection;
      this.#pc = pc;
      // https://developer.mozilla.org/en-US/docs/Web/API/RTCPeerConnection/track_event
      pc.ontrack = (event) => this.#receiveTrack(generation, event.track);
      // https://developer.mozilla.org/en-US/docs/Web/API/RTCPeerConnection/connectionstatechange_event
      pc.onconnectionstatechange = () => this.#changeConnectionState(generation, pc);
      // https://developer.mozilla.org/en-US/docs/Web/API/RTCPeerConnection/addTransceiver
      pc.addTransceiver("video", { direction: "recvonly" });
      pc.addTransceiver("audio", { direction: "recvonly" });
      // https://developer.mozilla.org/en-US/docs/Web/API/RTCPeerConnection/createOffer
      // https://developer.mozilla.org/en-US/docs/Web/API/RTCPeerConnection/setLocalDescription
      await pc.setLocalDescription(await pc.createOffer());
      if (generation !== this.#generation) {
        // Closed while the offer was made: no wait for the gathering must be left behind.
        return;
      }
      await this.#waitForIceGathering(pc);
      if (generation !== this.#generation) {
        return;
      }
      const offer = pc.localDescription?.sdp;
      if (!offer) {
        throw new Error("The connection made no offer.");
      }
      const answer = await this.#postOffer(offer);
      if (generation !== this.#generation) {
        return;
      }
      if (!answer.video && mayRetryWithoutVideo) {
        // The camera may only be taken for a moment: this connection goes, a new one comes, once.
        this.#teardown();
        this.#later(NO_VIDEO_RETRY_DELAY_MS, () => this.#begin(false));
        return;
      }
      // The answer is read before it is applied: applying it brings the tracks, and the video one is left aside when
      // the camera is down.
      this.#withVideo = answer.video;
      // https://developer.mozilla.org/en-US/docs/Web/API/RTCPeerConnection/setRemoteDescription
      await pc.setRemoteDescription({ type: "answer", sdp: answer.sdp });
      if (generation !== this.#generation) {
        return;
      }
      this.#media = answer.video ? "video" : "audio";
      // Something must arrive soon: a connection that stays stuck is a trouble, not a black screen with no word.
      this.#cancelFirstData = this.#later(FIRST_DATA_TIMEOUT_MS, () => this.#fail(generation, "broken"));
      // The connection may be made already: its event came before the answer was applied.
      // https://developer.mozilla.org/en-US/docs/Web/API/RTCPeerConnection/connectionState
      if (pc.connectionState === "connected") {
        this.#watchProgress(generation, pc);
      }
    } catch (error) {
      if (generation !== this.#generation) {
        // Replaced or closed while the step was failing: nothing to say, only the connection to close.
        connection?.close();
        return;
      }
      if (isNotPaired(error)) {
        // This device was removed: no new try.
        this.close();
        return;
      }
      console.warn("The live could not be had, trying again.", error);
      this.#fail(generation, "broken");
    }
  }

  /** The browser delivers a track of the current connection. */
  #receiveTrack(generation: number, track: MediaStreamTrack): void {
    if (generation !== this.#generation) {
      return;
    }
    this.#received.push(track);
    if (!this.#withVideo && track.kind === "video") {
      // The camera is down: this track would never carry an image, and Safari would play no sound with it.
      return;
    }
    this.#stream?.addTrack(track);
    this.#attached.push(track);
  }

  /** The browser tells the state of the current connection: a failure is a loss, a connection made starts the watch. */
  #changeConnectionState(generation: number, pc: RTCPeerConnection): void {
    if (generation !== this.#generation) {
      return;
    }
    if (pc.connectionState === "failed") {
      this.#fail(generation, "broken");
    } else if (pc.connectionState === "connected") {
      this.#watchProgress(generation, pc);
    }
    // `disconnected` is often brief: if it lasts, nothing arrives, and the watch says so.
  }

  /**
   * Starts to watch what the connection receives, once it is made and its answer applied. The first thing received
   * makes the session `playing` (or `audio-only`); after that, a counter that stops makes it `frozen`.
   *
   * Before the first data the watch reads all the same, to see it come, but it judges nothing: the reads give it
   * `null`. A connection that received nothing is not a frozen image (none ever came, and a camera that starts cold
   * may be slow): only `FIRST_DATA_TIMEOUT_MS` decides, with `broken`. A counter that cannot be read (`null`) is
   * not the first data; once the first data came, a counter that can no longer be read, or a read that never answers,
   * is a freeze like a counter that stops.
   */
  #watchProgress(generation: number, pc: RTCPeerConnection): void {
    const kind = this.#media;
    if (this.#watch !== null || kind === null) {
      return;
    }
    const read = async (): Promise<number | null> => {
      const received = await this.#readCounter(pc, kind);
      if (!this.#dataSeen) {
        if (received === null || received <= 0) {
          return null;
        }
        this.#receiving(generation, kind);
      }
      return received;
    };
    this.#watch = new ProgressWatch(read, () => this.#fail(generation, "frozen"), this.#now);
    this.#watch.start();
  }

  /** Something arrived: the live plays (or plays the sound alone), and the trouble, if there was one, is over. */
  #receiving(generation: number, kind: MediaKind): void {
    if (generation !== this.#generation) {
      return;
    }
    this.#dataSeen = true;
    this.#cancelFirstData?.();
    this.#cancelFirstData = null;
    const status = kind === "video" ? "playing" : "audio-only";
    this.#setSnapshot({ status, stream: this.#stream, trouble: "none", troubleSince: null });
  }

  /**
   * The live is lost, or could not be had: the connection is dropped, the session is `retrying`, and a new try follows.
   * The first one of a trouble comes at once; the next ones every `LIVE_RETRY_MS`.
   */
  #fail(generation: number, trouble: "broken" | "frozen"): void {
    if (generation !== this.#generation) {
      return;
    }
    const since = this.#snapshot.troubleSince;
    this.#teardown();
    const current = this.#generation;
    this.#setSnapshot({ status: "retrying", stream: this.#stream, trouble, troubleSince: since ?? this.#now() });
    if (current !== this.#generation) {
      // A listener closed the live while it was told: it is obeyed, no new try follows.
      return;
    }
    if (since === null) {
      this.#begin(true);
    } else {
      this.#later(LIVE_RETRY_MS, () => this.#begin(true));
    }
  }

  /** Waits for the end of the ICE gathering, `ICE_GATHERING_MAX_MS` at the most, or until `close()` drops the wait. */
  #waitForIceGathering(pc: RTCPeerConnection): Promise<void> {
    // https://developer.mozilla.org/en-US/docs/Web/API/RTCPeerConnection/iceGatheringState
    if (pc.iceGatheringState === "complete") {
      return Promise.resolve();
    }
    return new Promise((resolve) => {
      const done = (): void => {
        clearTimeout(timer);
        pc.removeEventListener("icegatheringstatechange", onChange);
        this.#cancels.delete(done);
        resolve();
      };
      const onChange = (): void => {
        if (pc.iceGatheringState === "complete") {
          done();
        }
      };
      const timer = setTimeout(done, ICE_GATHERING_MAX_MS);
      this.#cancels.add(done);
      // https://developer.mozilla.org/en-US/docs/Web/API/RTCPeerConnection/icegatheringstatechange_event
      pc.addEventListener("icegatheringstatechange", onChange);
    });
  }

  /** Runs `task` after `ms`, unless `close()` or a new try drops the wait first. Gives the function that drops it. */
  #later(ms: number, task: () => void): () => void {
    const cancel = (): void => {
      clearTimeout(timer);
      this.#cancels.delete(cancel);
    };
    // https://developer.mozilla.org/en-US/docs/Web/API/Window/setTimeout
    const timer = setTimeout(() => {
      this.#cancels.delete(cancel);
      task();
    }, ms);
    this.#cancels.add(cancel);
    return cancel;
  }

  /**
   * Drops everything the current try holds, and the waits: the watch, the tracks (stopped, and taken out of the
   * stream), the connection (closed). Whatever comes back from that try later finds another generation and is ignored.
   */
  #teardown(): void {
    this.#generation += 1;
    for (const cancel of [...this.#cancels]) {
      cancel();
    }
    this.#cancelFirstData = null;
    this.#dataSeen = false;
    this.#watch?.stop();
    this.#watch = null;
    for (const track of this.#received) {
      // https://developer.mozilla.org/en-US/docs/Web/API/MediaStreamTrack/stop
      track.stop();
    }
    for (const track of this.#attached) {
      // https://developer.mozilla.org/en-US/docs/Web/API/MediaStream/removeTrack
      this.#stream?.removeTrack(track);
    }
    this.#received = [];
    this.#attached = [];
    this.#media = null;
    this.#withVideo = true;
    const pc = this.#pc;
    this.#pc = null;
    // https://developer.mozilla.org/en-US/docs/Web/API/RTCPeerConnection/close
    pc?.close();
  }

  #setSnapshot(next: LiveSnapshot): void {
    const current = this.#snapshot;
    if (
      next.status === current.status &&
      next.stream === current.stream &&
      next.trouble === current.trouble &&
      next.troubleSince === current.troubleSince
    ) {
      return;
    }
    this.#snapshot = next;
    for (const listener of [...this.#listeners]) {
      listener();
    }
  }
}
