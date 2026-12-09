/** The kinds of track the babyphone sends. */
export type FakeTrackKind = "video" | "audio";

/**
 * A track for the tests: it carries nothing, and tells whether the app stopped it.
 *
 * https://developer.mozilla.org/en-US/docs/Web/API/MediaStreamTrack
 */
export class FakeTrack {
  readonly kind: FakeTrackKind;
  /** Whether `stop()` was called. */
  stopped = false;

  // No parameter properties: `erasableSyntaxOnly` refuses them.
  constructor(kind: FakeTrackKind) {
    this.kind = kind;
  }

  /** https://developer.mozilla.org/en-US/docs/Web/API/MediaStreamTrack/stop */
  stop(): void {
    this.stopped = true;
  }
}

/** A track of the given kind, as the babyphone's side of a connection delivers it. */
export function fakeTrack(kind: FakeTrackKind): FakeTrack {
  return new FakeTrack(kind);
}

/**
 * A `MediaStream` for the tests: it holds the tracks the app adds, and `kinds()` tells which.
 *
 * https://developer.mozilla.org/en-US/docs/Web/API/MediaStream
 */
export class FakeMediaStream {
  readonly #tracks: FakeTrack[] = [];

  /** https://developer.mozilla.org/en-US/docs/Web/API/MediaStream/addTrack */
  addTrack(track: FakeTrack): void {
    if (!this.#tracks.includes(track)) {
      this.#tracks.push(track);
    }
  }

  /** https://developer.mozilla.org/en-US/docs/Web/API/MediaStream/removeTrack */
  removeTrack(track: FakeTrack): void {
    const index = this.#tracks.indexOf(track);
    if (index >= 0) {
      this.#tracks.splice(index, 1);
    }
  }

  /** The tracks it carries now. */
  getTracks(): FakeTrack[] {
    return [...this.#tracks];
  }

  /** The kinds of the tracks it carries, in the order they came: what a test compares. */
  kinds(): FakeTrackKind[] {
    return this.#tracks.map((track) => track.kind);
  }
}

/** What the fake connections do: a test changes it in the middle of its scenario, the next steps follow it. */
export type FakeBehavior = {
  /** The tracks the babyphone's side delivers when the app applies the answer (a stuck video track comes too). */
  remoteTracks: FakeTrackKind[];
  /** `complete`: the ICE gathering is over when the offer is set. `stuck`: it goes on until `finishGathering()`. */
  gathering: "complete" | "stuck";
  /** Whether applying the answer is refused. */
  rejectAnswer: boolean;
  /** Whether the connection is made (`connected`, with its event) while the answer is being applied. */
  connectWhileAnswering: boolean;
  /** Whether `createOffer()` waits for `releaseOffer()` before it gives its offer. */
  holdOffer: boolean;
  /** Whether `setRemoteDescription()` waits for `releaseAnswer()` before it resolves (the tracks come before). */
  holdAnswer: boolean;
};

/** The behavior of a connection that does nothing special: the babyphone sends a video and a sound track. */
export function fakeBehavior(): FakeBehavior {
  return {
    remoteTracks: ["video", "audio"],
    gathering: "complete",
    rejectAnswer: false,
    connectWhileAnswering: false,
    holdOffer: false,
    holdAnswer: false,
  };
}

/**
 * A `RTCPeerConnection` for the tests: it connects to nothing. It keeps what the app asked of it (`config`,
 * `transceivers`, the offer, the answer), delivers the tracks of `behavior.remoteTracks` in `setRemoteDescription`
 * (through `ontrack`, as the browser does), and its `connectionState` is set by hand (`setConnectionState`).
 *
 * https://developer.mozilla.org/en-US/docs/Web/API/RTCPeerConnection
 */
export class FakePeerConnection {
  /** What the connection was created with. */
  readonly config: RTCConfiguration;
  /** The transceivers added, in order. */
  readonly transceivers: { kind: string; direction: string | undefined }[] = [];
  /** The SDP of its offer: not the same as that of any other connection of the test. */
  readonly offerSdp: string;
  /** The tracks it delivered. */
  readonly tracks: FakeTrack[] = [];
  /** The statistics `getStats` gives (`type`, `kind`, `framesDecoded`, `bytesReceived`…). */
  stats: Record<string, unknown>[] = [];
  localDescription: { type: string; sdp: string } | null = null;
  remoteDescription: { type: string; sdp: string } | null = null;
  connectionState: RTCPeerConnectionState = "new";
  iceGatheringState: RTCIceGatheringState = "new";
  /** Whether `close()` was called. */
  closed = false;
  ontrack: ((event: RTCTrackEvent) => void) | null = null;
  onconnectionstatechange: (() => void) | null = null;
  /** Gives the offer a held `createOffer()` waits for (only while one is held). */
  releaseOffer: () => void = () => {};
  /** Resolves a held `setRemoteDescription()` (only while one is held). */
  releaseAnswer: () => void = () => {};
  readonly #behavior: FakeBehavior;
  readonly #gatheringListeners = new Set<() => void>();

  // No parameter properties: `erasableSyntaxOnly` refuses them.
  constructor(config: RTCConfiguration, index: number, behavior: FakeBehavior) {
    this.config = config;
    this.offerSdp = `v=0 offer-${index}`;
    this.#behavior = behavior;
  }

  /** The connection as the type the app asks for: the only place the fake is taken for a real one. */
  asPeerConnection(): RTCPeerConnection {
    return this as unknown as RTCPeerConnection;
  }

  addTransceiver(kind: string, init?: { direction?: string }): void {
    this.transceivers.push({ kind, direction: init?.direction });
  }

  createOffer(): Promise<{ type: string; sdp: string }> {
    const offer = { type: "offer", sdp: this.offerSdp };
    if (!this.#behavior.holdOffer) {
      return Promise.resolve(offer);
    }
    return new Promise((resolve) => {
      this.releaseOffer = () => resolve(offer);
    });
  }

  setLocalDescription(description: { type: string; sdp: string }): Promise<void> {
    this.localDescription = description;
    if (this.#behavior.gathering === "complete") {
      this.finishGathering();
    } else {
      this.iceGatheringState = "gathering";
    }
    return Promise.resolve();
  }

  /** The ICE gathering ends: `iceGatheringState` becomes `complete` and `icegatheringstatechange` fires. */
  finishGathering(): void {
    this.iceGatheringState = "complete";
    for (const listener of [...this.#gatheringListeners]) {
      listener();
    }
  }

  addEventListener(type: string, listener: () => void): void {
    if (type === "icegatheringstatechange") {
      this.#gatheringListeners.add(listener);
    }
  }

  removeEventListener(type: string, listener: () => void): void {
    if (type === "icegatheringstatechange") {
      this.#gatheringListeners.delete(listener);
    }
  }

  setRemoteDescription(description: { type: string; sdp: string }): Promise<void> {
    if (this.#behavior.rejectAnswer) {
      return Promise.reject(new DOMException("The answer does not fit the offer.", "InvalidAccessError"));
    }
    this.remoteDescription = description;
    // The browser fires `track` while it applies the answer, before the promise resolves.
    for (const kind of this.#behavior.remoteTracks) {
      this.deliverTrack(kind);
    }
    if (this.#behavior.connectWhileAnswering) {
      this.setConnectionState("connected");
    }
    if (!this.#behavior.holdAnswer) {
      return Promise.resolve();
    }
    return new Promise((resolve) => {
      this.releaseAnswer = resolve;
    });
  }

  /** A track of `kind` comes in and `ontrack` fires (a test also calls it late, on a connection that was replaced). */
  deliverTrack(kind: FakeTrackKind): FakeTrack {
    const track = fakeTrack(kind);
    this.tracks.push(track);
    this.ontrack?.({ track } as unknown as RTCTrackEvent);
    return track;
  }

  /** The connection goes to `state`, and `connectionstatechange` fires. */
  setConnectionState(state: RTCPeerConnectionState): void {
    this.connectionState = state;
    this.onconnectionstatechange?.();
  }

  getStats(): Promise<Map<string, unknown>> {
    return Promise.resolve(new Map(this.stats.map((stat, index) => [String(index), stat])));
  }

  /** https://developer.mozilla.org/en-US/docs/Web/API/RTCPeerConnection/close */
  close(): void {
    this.closed = true;
    // The browser does not fire `connectionstatechange` for a close the page asked for.
    this.connectionState = "closed";
  }
}

/** What `fakeWebRtc` gives: the connections and streams it made, its behavior, and the factories to hand to the app. */
export type FakeWebRtc = {
  /** How the connections behave: change it in the middle of a test. */
  behavior: FakeBehavior;
  /** The connections created so far, in order: a test counts them (`length`) and talks to one (`at(-1)`). */
  connections: FakePeerConnection[];
  /** The streams created so far, in order. */
  streams: FakeMediaStream[];
  /** For `LiveDeps.createPeerConnection`. */
  createPeerConnection: (config: RTCConfiguration) => RTCPeerConnection;
  /** For `LiveDeps.createStream`. */
  createStream: () => MediaStream;
};

/**
 * A fake WebRTC for the tests (jsdom has none): by default the babyphone's side delivers a video and a sound track, and
 * the ICE gathering ends at once.
 */
export function fakeWebRtc(): FakeWebRtc {
  const behavior = fakeBehavior();
  const connections: FakePeerConnection[] = [];
  const streams: FakeMediaStream[] = [];
  return {
    behavior,
    connections,
    streams,
    createPeerConnection(config) {
      const connection = new FakePeerConnection(config, connections.length + 1, behavior);
      connections.push(connection);
      return connection.asPeerConnection();
    },
    createStream() {
      const stream = new FakeMediaStream();
      streams.push(stream);
      return stream as unknown as MediaStream;
    },
  };
}
