import { afterEach, beforeEach, describe, expect, it, onTestFinished, vi } from "vitest";

import { ApiRefusal, configureApiClient, OFFER_TIMEOUT_MS, REQUEST_TIMEOUT_MS } from "../api/client.ts";
import { client } from "../api/generated/client.gen";
import { fakeWebRtc, type FakePeerConnection } from "../test/fakeWebRtc.ts";
import { FROZEN_MS } from "./progress.ts";
import {
  defaultLiveDeps,
  FIRST_DATA_TIMEOUT_MS,
  ICE_GATHERING_MAX_MS,
  LIVE_RETRY_MS,
  LiveSession,
  NO_VIDEO_RETRY_DELAY_MS,
  type LiveDeps,
} from "./session.ts";

/** The instant the fake clock starts at (a test only reads differences). */
const START = new Date("2026-12-09T10:00:00Z");

/** What the relay answers when the camera works, and when it does not. */
const WITH_VIDEO = { sdp: "answer with video", video: true };
const WITHOUT_VIDEO = { sdp: "answer without video", video: false };

/** What a session needs, with fake WebRTC, a relay the test scripts (`postOffer`) and counters the test moves. */
function setup(deps: Partial<LiveDeps> = {}) {
  const webrtc = fakeWebRtc();
  const postOffer = vi.fn<LiveDeps["postOffer"]>();
  const counters = { video: 0, audio: 0 };
  const readCounter = vi.fn<NonNullable<LiveDeps["readCounter"]>>((_connection, kind) =>
    Promise.resolve(counters[kind]),
  );
  const session = new LiveSession({
    createPeerConnection: webrtc.createPeerConnection,
    createStream: webrtc.createStream,
    postOffer,
    readCounter,
    now: () => Date.now(),
    ...deps,
  });
  // A session keeps timers: a test that leaves it open must not leak them into the next one.
  onTestFinished(() => session.close());
  return { session, webrtc, postOffer, counters, readCounter };
}

type Env = ReturnType<typeof setup>;

/** Lets everything that waits only for promises run (the timers do not move). */
async function settle(): Promise<void> {
  await vi.advanceTimersByTimeAsync(0);
}

/** Lets `ms` of the fake clock go by. */
async function wait(ms: number): Promise<void> {
  await vi.advanceTimersByTimeAsync(ms);
}

/** Lets `seconds` go by while the babyphone sends: each second brings new frames and new sound. */
async function flow(env: Env, seconds: number): Promise<void> {
  for (let second = 0; second < seconds; second += 1) {
    env.counters.video += 10;
    env.counters.audio += 100;
    await wait(1_000);
  }
}

/** The connection made at the `index`th try (0 is the first). */
function connectionAt(env: Env, index: number): FakePeerConnection {
  const connection = env.webrtc.connections[index];
  if (connection === undefined) {
    throw new Error(`The session made ${env.webrtc.connections.length} connection(s), not ${index + 1}.`);
  }
  return connection;
}

/** The browser reaches the babyphone on the `index`th connection. */
function connect(env: Env, index: number): void {
  connectionAt(env, index).setConnectionState("connected");
}

/** Opens a live on a relay that answers with video, up to the image flowing. */
async function playing(env: Env): Promise<void> {
  env.postOffer.mockResolvedValue(WITH_VIDEO);
  env.session.open();
  await settle();
  connect(env, 0);
  await flow(env, 1);
}

/** Opens a live on a camera that is down, up to the sound flowing alone: two answers without video. */
async function audioOnly(env: Env): Promise<void> {
  env.postOffer.mockResolvedValueOnce(WITHOUT_VIDEO).mockResolvedValueOnce(WITHOUT_VIDEO);
  env.session.open();
  await settle();
  await wait(NO_VIDEO_RETRY_DELAY_MS);
  connect(env, 1);
  await flow(env, 1);
}

/** The offers the relay received, in order. */
function offersPosted(env: Env): string[] {
  return env.postOffer.mock.calls.map(([offer]) => offer);
}

/** A promise that the test settles when it chooses: a relay that answers late. */
function deferred<T>(): { promise: Promise<T>; resolve: (value: T) => void } {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((done) => {
    resolve = done;
  });
  return { promise, resolve };
}

describe("LiveSession", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.setSystemTime(START);
    // A failed try is logged for whoever debugs the live: not in the output of the tests.
    vi.spyOn(console, "warn").mockImplementation(() => {});
  });

  afterEach(() => {
    vi.restoreAllMocks();
    vi.useRealTimers();
  });

  it("has the delays of the rules of the relay", () => {
    // THEN the pauses and the cap are those of the rules of lot 5
    expect(NO_VIDEO_RETRY_DELAY_MS).toBe(1_500);
    expect(LIVE_RETRY_MS).toBe(5_000);
    expect(ICE_GATHERING_MAX_MS).toBe(2_000);
    expect(FIRST_DATA_TIMEOUT_MS).toBe(10_000);
  });

  it("is idle until it is opened", () => {
    // GIVEN a session that was not opened
    const env = setup();

    // THEN it is idle, with no stream and no trouble, and it made no connection
    expect(env.session.snapshot()).toEqual({ status: "idle", stream: null, trouble: "none", troubleSince: null });
    expect(env.webrtc.connections).toHaveLength(0);
  });

  it("plays with video at the first answer", async () => {
    // GIVEN a relay that answers with video
    const env = setup();
    env.postOffer.mockResolvedValue(WITH_VIDEO);

    // WHEN the live opens
    env.session.open();

    // THEN it is connecting at once, and the stream is ready for the video element
    expect(env.session.snapshot()).toMatchObject({ status: "connecting", trouble: "none", troubleSince: null });
    expect(env.session.snapshot().stream).toBe(env.webrtc.streams[0]);

    // WHEN the answer is applied, the connection is made and the image flows
    await settle();
    connect(env, 0);
    await flow(env, 1);

    // THEN it plays, with the image and the sound in the stream, after one connection and one offer
    expect(env.session.snapshot()).toMatchObject({ status: "playing", trouble: "none", troubleSince: null });
    expect(env.webrtc.streams[0]?.kinds()).toEqual(["video", "audio"]);
    expect(env.webrtc.connections).toHaveLength(1);
    expect(env.postOffer).toHaveBeenCalledTimes(1);
    expect(env.webrtc.streams).toHaveLength(1);
  });

  it("does not play before the babyphone sends anything", async () => {
    // GIVEN an answer applied and a connection made, but no image yet
    const env = setup();
    env.postOffer.mockResolvedValue(WITH_VIDEO);
    env.session.open();
    await settle();
    connect(env, 0);

    // WHEN a second goes by with nothing received
    await wait(1_000);

    // THEN it is still connecting
    expect(env.session.snapshot().status).toBe("connecting");
  });

  it("opens a connection with no ICE server and two receive-only transceivers, and posts its offer", async () => {
    // GIVEN a relay that answers
    const env = setup();
    env.postOffer.mockResolvedValue(WITH_VIDEO);

    // WHEN the live opens
    env.session.open();
    await settle();

    // THEN the connection has no ICE server, a video then a sound transceiver in reception, and the relay got its offer
    const connection = connectionAt(env, 0);
    expect(connection.config).toEqual({ iceServers: [] });
    expect(connection.transceivers).toEqual([
      { kind: "video", direction: "recvonly" },
      { kind: "audio", direction: "recvonly" },
    ]);
    expect(offersPosted(env)).toEqual([connection.offerSdp]);
    // AND the answer was applied to that connection
    expect(connection.remoteDescription).toEqual({ type: "answer", sdp: WITH_VIDEO.sdp });
  });

  it("posts the offer as soon as the ICE gathering ends", async () => {
    // GIVEN a gathering that has not ended
    const env = setup();
    env.webrtc.behavior.gathering = "stuck";
    env.postOffer.mockResolvedValue(WITH_VIDEO);
    env.session.open();
    await settle();
    expect(env.postOffer).not.toHaveBeenCalled();

    // WHEN it ends
    connectionAt(env, 0).finishGathering();
    await settle();

    // THEN the offer is posted, with no wait for the cap
    expect(env.postOffer).toHaveBeenCalledTimes(1);
  });

  it("posts the offer after 2 s when the ICE gathering does not end", async () => {
    // GIVEN a gathering that never ends
    const env = setup();
    env.webrtc.behavior.gathering = "stuck";
    env.postOffer.mockResolvedValue(WITH_VIDEO);
    env.session.open();

    // WHEN the cap is not reached yet, THEN nothing is posted
    await wait(ICE_GATHERING_MAX_MS - 1);
    expect(env.postOffer).not.toHaveBeenCalled();

    // WHEN it is reached, THEN the offer goes as it is
    await wait(1);
    expect(env.postOffer).toHaveBeenCalledTimes(1);
  });

  it("no video then video uses a new connection and a new offer after 1.5 s", async () => {
    // GIVEN a camera that is not free at the first answer, and free at the second
    const env = setup();
    env.postOffer.mockResolvedValueOnce(WITHOUT_VIDEO).mockResolvedValueOnce(WITH_VIDEO);

    // WHEN the live opens and the first answer comes
    env.session.open();
    await settle();

    // THEN the first connection is closed, and the opening goes on: no trouble
    expect(connectionAt(env, 0).closed).toBe(true);
    expect(env.session.snapshot()).toMatchObject({ status: "connecting", trouble: "none", troubleSince: null });

    // WHEN 1.4 s have gone by, THEN nothing happened yet
    await wait(NO_VIDEO_RETRY_DELAY_MS - 100);
    expect(env.webrtc.connections).toHaveLength(1);
    expect(env.postOffer).toHaveBeenCalledTimes(1);

    // WHEN it reaches 1.5 s, THEN a second connection posts a second offer
    await wait(100);
    expect(env.webrtc.connections).toHaveLength(2);
    expect(env.postOffer).toHaveBeenCalledTimes(2);
    const [first, second] = offersPosted(env);
    expect(first).not.toBe(second);

    // WHEN the connection is made and the image flows, THEN it plays with the image and the sound
    connect(env, 1);
    await flow(env, 1);
    expect(env.session.snapshot()).toMatchObject({ status: "playing", trouble: "none", troubleSince: null });
    expect(env.webrtc.streams[0]?.kinds()).toEqual(["video", "audio"]);
    expect(connectionAt(env, 1).closed).toBe(false);
  });

  it("two answers without video give audio only with the audio tracks alone", async () => {
    // GIVEN a camera that is down, and a babyphone that still sends its stuck video track with the sound
    const env = setup();
    expect(env.webrtc.behavior.remoteTracks).toEqual(["video", "audio"]);

    // WHEN the live opens and both answers say there is no video
    await audioOnly(env);

    // THEN it is audio only, after two connections, with the sound track alone in the stream
    expect(env.session.snapshot()).toMatchObject({ status: "audio-only", trouble: "none", troubleSince: null });
    expect(env.webrtc.connections).toHaveLength(2);
    expect(env.webrtc.streams[0]?.kinds()).toEqual(["audio"]);

    // AND it does not try a third time while the sound goes on
    await flow(env, 30);
    expect(env.webrtc.connections).toHaveLength(2);
    expect(env.session.snapshot().status).toBe("audio-only");
  });

  it("reads the answer before applying it: the video track of a no-video answer is never attached", async () => {
    // GIVEN a relay that says no video twice, and the stuck video track that comes before the sound track
    const env = setup();
    env.postOffer.mockResolvedValue(WITHOUT_VIDEO);
    env.session.open();
    await settle();
    await wait(NO_VIDEO_RETRY_DELAY_MS);

    // THEN the second connection delivered a video and a sound track, and only the sound one is in the stream
    expect(connectionAt(env, 1).tracks.map((track) => track.kind)).toEqual(["video", "audio"]);
    expect(env.webrtc.streams[0]?.kinds()).toEqual(["audio"]);
  });

  it("watches the sound, not the image, when there is audio only", async () => {
    // GIVEN a live that is audio only
    const env = setup();
    await audioOnly(env);

    // THEN the sound was read, and the video never
    expect(env.readCounter).toHaveBeenCalled();
    expect(env.readCounter.mock.calls.every(([, kind]) => kind === "audio")).toBe(true);

    // WHEN the sound stops while the video counter would still grow, and the next try finds a working camera
    env.postOffer.mockResolvedValue(WITH_VIDEO);
    env.counters.video += 1_000;
    await wait(FROZEN_MS + 1_000);

    // THEN the dead sound is found: frozen, and a new connection
    expect(env.session.snapshot()).toMatchObject({ status: "retrying", trouble: "frozen" });
    expect(env.webrtc.connections).toHaveLength(3);
  });

  it("never posts the same offer twice", async () => {
    // GIVEN a relay that never answers (every try fails)
    const env = setup();
    env.postOffer.mockRejectedValue(new TypeError("Failed to fetch"));

    // WHEN five tries fail
    env.session.open();
    await settle();
    await wait(LIVE_RETRY_MS);
    await wait(LIVE_RETRY_MS);
    await wait(LIVE_RETRY_MS);

    // THEN the relay got five offers, all different, each from its own connection
    expect(env.postOffer).toHaveBeenCalledTimes(5);
    const offers = offersPosted(env);
    expect(new Set(offers).size).toBe(5);
    expect(offers).toEqual(env.webrtc.connections.map((connection) => connection.offerSdp));
    // AND every connection was closed
    expect(env.webrtc.connections.every((connection) => connection.closed)).toBe(true);
  });

  it("an offer refused because the device was removed closes the live, with no new try", async () => {
    // GIVEN a relay that no longer knows this device
    const env = setup();
    env.postOffer.mockRejectedValue(new ApiRefusal(401, "not_paired", "x"));

    // WHEN the live opens, and time goes by
    env.session.open();
    await wait(LIVE_RETRY_MS * 3);

    // THEN one offer went, and the live is closed
    expect(env.postOffer).toHaveBeenCalledTimes(1);
    expect(env.session.snapshot().status).toBe("closed");
    expect(connectionAt(env, 0).closed).toBe(true);
  });

  it("an unreachable relay is retried at once, then every 5 s", async () => {
    // GIVEN a relay that does not answer
    const env = setup();
    env.postOffer.mockRejectedValue(new DOMException("The operation timed out.", "TimeoutError"));

    // WHEN the live opens
    env.session.open();
    await settle();

    // THEN the first try failed, a second one followed at once, and the live is retrying with a trouble
    expect(env.postOffer).toHaveBeenCalledTimes(2);
    expect(env.session.snapshot()).toMatchObject({
      status: "retrying",
      trouble: "broken",
      troubleSince: START.getTime(),
    });

    // WHEN 4.9 s go by, THEN no third try yet
    await wait(LIVE_RETRY_MS - 100);
    expect(env.postOffer).toHaveBeenCalledTimes(2);

    // WHEN it reaches 5 s, THEN the third try starts, and the next one comes 5 s later
    await wait(100);
    expect(env.postOffer).toHaveBeenCalledTimes(3);
    await wait(LIVE_RETRY_MS - 100);
    expect(env.postOffer).toHaveBeenCalledTimes(3);
    await wait(100);
    expect(env.postOffer).toHaveBeenCalledTimes(4);

    // AND the trouble began at the first failure and is still the same one
    expect(env.session.snapshot()).toMatchObject({
      status: "retrying",
      trouble: "broken",
      troubleSince: START.getTime(),
    });
  });

  it.each([
    ["a refusal of the relay", new ApiRefusal(503, "live_unavailable", "go2rtc does not answer")],
    ["a network error", new TypeError("Failed to fetch")],
    ["a timeout", new DOMException("The operation timed out.", "TimeoutError")],
    ["an error without a body", {}],
    ["a text", "<html>Bad Gateway</html>"],
  ])("%s is a broken live", async (_name, failure) => {
    // GIVEN a relay that fails that way
    const env = setup();
    env.postOffer.mockRejectedValue(failure);

    // WHEN the live opens
    env.session.open();
    await settle();

    // THEN the live is retrying, broken
    expect(env.session.snapshot()).toMatchObject({ status: "retrying", trouble: "broken" });
  });

  it("an answer the browser cannot apply is a broken live", async () => {
    // GIVEN an answer that does not fit the offer
    const env = setup();
    env.postOffer.mockResolvedValue(WITH_VIDEO);
    env.webrtc.behavior.rejectAnswer = true;

    // WHEN the live opens
    env.session.open();
    await settle();

    // THEN the connection is closed, and the live is retrying, broken
    expect(connectionAt(env, 0).closed).toBe(true);
    expect(env.session.snapshot()).toMatchObject({ status: "retrying", trouble: "broken" });
  });

  it("keeps the start of the trouble across the retries until the image flows again", async () => {
    // GIVEN a relay that fails three times, then works
    const env = setup();
    env.postOffer
      .mockRejectedValueOnce(new TypeError("Failed to fetch"))
      .mockRejectedValueOnce(new TypeError("Failed to fetch"))
      .mockRejectedValueOnce(new TypeError("Failed to fetch"))
      .mockResolvedValue(WITH_VIDEO);
    env.session.open();
    await settle();
    const since = START.getTime();
    expect(env.session.snapshot()).toMatchObject({ trouble: "broken", troubleSince: since });

    // WHEN the third try fails too, THEN the trouble began at the first failure
    await wait(LIVE_RETRY_MS);
    expect(env.session.snapshot()).toMatchObject({ status: "retrying", trouble: "broken", troubleSince: since });

    // WHEN the fourth try is answered, but nothing flows yet, THEN it is still a trouble, from the same instant
    await wait(LIVE_RETRY_MS);
    expect(env.webrtc.connections).toHaveLength(4);
    connect(env, 3);
    await wait(500);
    expect(env.session.snapshot()).toMatchObject({ status: "retrying", trouble: "broken", troubleSince: since });

    // WHEN the image flows, THEN it plays and the trouble is over
    await flow(env, 1);
    expect(env.session.snapshot()).toMatchObject({ status: "playing", trouble: "none", troubleSince: null });
  });

  it("a failed connection is replaced by a new one", async () => {
    // GIVEN a live that plays
    const env = setup();
    await playing(env);
    const first = connectionAt(env, 0);
    const failedAt = Date.now();

    // WHEN the browser says the connection failed
    first.setConnectionState("failed");

    // THEN a new connection is made at once, the old one is closed with its tracks stopped and out of the stream
    expect(env.webrtc.connections).toHaveLength(2);
    expect(first.closed).toBe(true);
    expect(first.tracks.every((track) => track.stopped)).toBe(true);
    expect(env.webrtc.streams[0]?.kinds()).toEqual([]);
    // AND the live is retrying, broken, from now
    expect(env.session.snapshot()).toMatchObject({ status: "retrying", trouble: "broken", troubleSince: failedAt });

    // WHEN the new connection is answered and the image flows
    await settle();
    connect(env, 1);
    await flow(env, 1);

    // THEN it plays again, in the same stream, and the trouble is over
    expect(env.session.snapshot()).toMatchObject({ status: "playing", trouble: "none", troubleSince: null });
    expect(env.webrtc.streams).toHaveLength(1);
    expect(env.webrtc.streams[0]?.kinds()).toEqual(["video", "audio"]);
  });

  it("a connection that is only disconnected is left alone", async () => {
    // GIVEN a live that plays
    const env = setup();
    await playing(env);

    // WHEN the connection is disconnected for a moment, and the image keeps flowing
    connectionAt(env, 0).setConnectionState("disconnected");
    await flow(env, 2);

    // THEN nothing was replaced
    expect(env.webrtc.connections).toHaveLength(1);
    expect(env.session.snapshot().status).toBe("playing");
  });

  it("a frozen image gives frozen and a new connection", async () => {
    // GIVEN a live that plays
    const env = setup();
    await playing(env);
    await flow(env, 1);

    // WHEN the image stops: 2.9 s later, it is not frozen yet
    await wait(FROZEN_MS - 100);
    expect(env.session.snapshot().status).toBe("playing");
    expect(env.webrtc.connections).toHaveLength(1);

    // WHEN it reaches 3 s without a new frame
    await wait(100);

    // THEN the live is retrying, frozen, with a new connection made at once, and the old one closed
    expect(env.session.snapshot()).toMatchObject({ status: "retrying", trouble: "frozen", troubleSince: Date.now() });
    expect(env.webrtc.connections).toHaveLength(2);
    expect(connectionAt(env, 0).closed).toBe(true);

    // WHEN the new connection brings the image back
    await settle();
    connect(env, 1);
    await flow(env, 1);

    // THEN it plays again
    expect(env.session.snapshot()).toMatchObject({ status: "playing", trouble: "none", troubleSince: null });
  });

  it("a clock set back while the image stops does not hide the freeze", async () => {
    // GIVEN an image that plays, on the clock of the app, then stops for 1 s
    const env = setup({ now: undefined });
    await playing(env);
    await wait(1_000);

    // WHEN the time of the device is set back by an hour, and the image is still for 3 s in all
    vi.setSystemTime(new Date(Date.now() - 3_600_000));
    await wait(FROZEN_MS - 1_000);

    // THEN the live is retrying, frozen
    expect(env.session.snapshot()).toMatchObject({ status: "retrying", trouble: "frozen" });
  });

  it("watches a connection that was made while the answer was being applied", async () => {
    // GIVEN a browser that makes the connection (and fires its event) before the answer is applied
    const env = setup();
    env.webrtc.behavior.connectWhileAnswering = true;
    env.postOffer.mockResolvedValue(WITH_VIDEO);
    env.session.open();
    await settle();

    // WHEN the image flows
    await flow(env, 1);

    // THEN the watch was started all the same: it plays
    expect(env.session.snapshot().status).toBe("playing");

    // WHEN the image stops, THEN the watch finds it 3 s after the start of the watch (2 s from now): frozen
    await wait(FROZEN_MS - 1_000);
    expect(env.session.snapshot()).toMatchObject({ status: "retrying", trouble: "frozen" });
  });

  it("a connection that is made but carries nothing is not a frozen image, it is broken at 10 s", async () => {
    // GIVEN a connection that is made, with an answer that promised video, and a camera that sends nothing
    const env = setup();
    env.postOffer.mockResolvedValue(WITH_VIDEO);
    env.session.open();
    await settle();
    connect(env, 0);

    // WHEN 9.9 s go by (far more than the 3 s of a frozen image), THEN it is still trying, with no trouble
    await wait(FIRST_DATA_TIMEOUT_MS - 100);
    expect(env.session.snapshot()).toMatchObject({ status: "connecting", trouble: "none", troubleSince: null });
    expect(env.webrtc.connections).toHaveLength(1);

    // WHEN it reaches 10 s, THEN it is a broken live (no image ever came), and a new connection posts a new offer
    await wait(100);
    expect(env.session.snapshot()).toMatchObject({ status: "retrying", trouble: "broken", troubleSince: Date.now() });
    expect(connectionAt(env, 0).closed).toBe(true);
    expect(env.webrtc.connections).toHaveLength(2);
    await settle();
    const [first, second] = offersPosted(env);
    expect(first).not.toBe(second);
  });

  it("the 3 s of a frozen image count from the first data, not from the connection", async () => {
    // GIVEN a connection that is made, and a cold camera that sends nothing for 4 s
    const env = setup();
    env.postOffer.mockResolvedValue(WITH_VIDEO);
    env.session.open();
    await settle();
    connect(env, 0);
    await wait(4_000);

    // THEN it is not frozen: no image came, so none stopped
    expect(env.session.snapshot()).toMatchObject({ status: "connecting", trouble: "none" });

    // WHEN the first image comes, and then stops: 2.9 s later it is not frozen yet
    env.counters.video = 10;
    await wait(1_000);
    expect(env.session.snapshot().status).toBe("playing");
    await wait(FROZEN_MS - 100);
    expect(env.session.snapshot().status).toBe("playing");

    // WHEN it reaches 3 s without a new frame, THEN it is frozen, and a new connection is made
    await wait(100);
    expect(env.session.snapshot()).toMatchObject({ status: "retrying", trouble: "frozen" });
    expect(env.webrtc.connections).toHaveLength(2);
  });

  it("a counter that could never be read is neither the first data nor a freeze", async () => {
    // GIVEN a browser that gives no number for what it received
    const env = setup();
    env.readCounter.mockResolvedValue(null);
    env.postOffer.mockResolvedValue(WITH_VIDEO);
    env.session.open();
    await settle();
    connect(env, 0);

    // WHEN 9.9 s go by, THEN it did not play and is not frozen
    await wait(FIRST_DATA_TIMEOUT_MS - 100);
    expect(env.session.snapshot()).toMatchObject({ status: "connecting", trouble: "none" });

    // WHEN it reaches 10 s, THEN the wait for the first data decides: broken
    await wait(100);
    expect(env.session.snapshot()).toMatchObject({ status: "retrying", trouble: "broken" });
  });

  it.each([
    { name: "gives no number any more", stuck: () => Promise.resolve(null) },
    { name: "never answers any more", stuck: () => new Promise<null>(() => {}) },
  ])("a counter that $name after the image came is a frozen live, with a new connection", async ({ stuck }) => {
    // GIVEN a live that plays, and a browser whose statistics then stop telling anything
    const env = setup();
    await playing(env);
    await flow(env, 1);
    env.readCounter.mockImplementation(stuck);

    // WHEN 2.9 s go by, THEN it still plays
    await wait(FROZEN_MS - 100);
    expect(env.session.snapshot().status).toBe("playing");

    // WHEN 3 s have gone by, THEN the live is frozen, and tries again at once
    await wait(100);
    expect(env.session.snapshot()).toMatchObject({ status: "retrying", trouble: "frozen" });
    expect(env.webrtc.connections).toHaveLength(2);
    expect(connectionAt(env, 0).closed).toBe(true);
  });

  it("a connection stuck before any data is a broken live after 10 s", async () => {
    // GIVEN an answer applied on a connection that never gets made (stuck in connecting)
    const env = setup();
    env.postOffer.mockResolvedValue(WITH_VIDEO);
    env.session.open();
    await settle();

    // WHEN 9.9 s go by, THEN it is still trying, with no trouble
    await wait(FIRST_DATA_TIMEOUT_MS - 100);
    expect(env.session.snapshot()).toMatchObject({ status: "connecting", trouble: "none", troubleSince: null });
    expect(env.webrtc.connections).toHaveLength(1);

    // WHEN it reaches 10 s without data
    await wait(100);

    // THEN the try is a broken live: its connection is closed, and a new connection posts a new offer at once
    expect(env.session.snapshot()).toMatchObject({ status: "retrying", trouble: "broken", troubleSince: Date.now() });
    expect(connectionAt(env, 0).closed).toBe(true);
    expect(env.webrtc.connections).toHaveLength(2);
    await settle();
    expect(env.postOffer).toHaveBeenCalledTimes(2);
    const [first, second] = offersPosted(env);
    expect(first).not.toBe(second);
  });

  it("waits 5 s between tries when a connection stays stuck again", async () => {
    // GIVEN a connection stuck for 10 s, replaced at once by a new one that is stuck too
    const env = setup();
    env.postOffer.mockResolvedValue(WITH_VIDEO);
    env.session.open();
    await settle();
    await wait(FIRST_DATA_TIMEOUT_MS);
    expect(env.webrtc.connections).toHaveLength(2);
    const since = Date.now();

    // WHEN the second one gets no data for 10 s either
    await wait(FIRST_DATA_TIMEOUT_MS);

    // THEN the third try waits for its 5 s, and the trouble began at the first failure
    expect(env.webrtc.connections).toHaveLength(2);
    expect(env.session.snapshot()).toMatchObject({ status: "retrying", trouble: "broken", troubleSince: since });
    await wait(LIVE_RETRY_MS - 100);
    expect(env.webrtc.connections).toHaveLength(2);
    await wait(100);
    expect(env.webrtc.connections).toHaveLength(3);
  });

  it("data at 9 s plays, and the wait for the first data never fires afterwards", async () => {
    // GIVEN an answer applied, and a connection that is made late
    const env = setup();
    env.postOffer.mockResolvedValue(WITH_VIDEO);
    env.session.open();
    await settle();
    await wait(8_000);
    connect(env, 0);

    // WHEN the image arrives at 9 s
    await flow(env, 1);

    // THEN it plays
    expect(env.session.snapshot()).toMatchObject({ status: "playing", trouble: "none", troubleSince: null });

    // WHEN the 10 s of the first data go by while the image keeps flowing
    await flow(env, 6);

    // THEN nothing was replaced and it still plays
    expect(env.webrtc.connections).toHaveLength(1);
    expect(env.session.snapshot()).toMatchObject({ status: "playing", trouble: "none", troubleSince: null });
  });

  it("a new try drops the wait for the first data of the old one", async () => {
    // GIVEN a connection stuck for 5 s, then failed: a new try began at once
    const env = setup();
    env.postOffer.mockResolvedValue(WITH_VIDEO);
    env.session.open();
    await settle();
    await wait(5_000);
    connectionAt(env, 0).setConnectionState("failed");
    await settle();
    expect(env.webrtc.connections).toHaveLength(2);

    // WHEN the 10 s of the old try go by (5 s from now), THEN the new try is not touched
    await wait(5_100);
    expect(env.webrtc.connections).toHaveLength(2);

    // WHEN the 10 s of the new try go by, THEN it counts as stuck
    await wait(FIRST_DATA_TIMEOUT_MS - 5_100);
    expect(env.session.snapshot()).toMatchObject({ status: "retrying", trouble: "broken" });
  });

  it("close drops the wait for the first data", async () => {
    // GIVEN an answer applied on a connection that is not made
    const env = setup();
    env.postOffer.mockResolvedValue(WITH_VIDEO);
    env.session.open();
    await settle();
    await wait(5_000);

    // WHEN the live is closed, and the 10 s go by
    env.session.close();
    expect(vi.getTimerCount()).toBe(0);
    await wait(60_000);

    // THEN no other try was made, and the session is closed with no trouble
    expect(env.webrtc.connections).toHaveLength(1);
    expect(env.session.snapshot()).toEqual({ status: "closed", stream: null, trouble: "none", troubleSince: null });
  });

  it("keeps the freeze as the start of the trouble when the new connection carries nothing", async () => {
    // GIVEN a live that plays, then freezes: a new connection is made at once
    const env = setup();
    await playing(env);
    await flow(env, 1);
    await wait(FROZEN_MS);
    expect(env.session.snapshot()).toMatchObject({ status: "retrying", trouble: "frozen" });
    expect(env.webrtc.connections).toHaveLength(2);
    const frozenAt = Date.now();

    // WHEN the new connection is made, and carries nothing (a connection counts from 0)
    await settle();
    env.counters.video = 0;
    env.counters.audio = 0;
    connect(env, 1);
    await wait(FIRST_DATA_TIMEOUT_MS);

    // THEN it is broken after 10 s, the trouble began at the freeze, and the next try waits for its 5 s
    expect(env.session.snapshot()).toMatchObject({ status: "retrying", trouble: "broken", troubleSince: frozenAt });
    expect(env.webrtc.connections).toHaveLength(2);
    await wait(LIVE_RETRY_MS - 100);
    expect(env.webrtc.connections).toHaveLength(2);
    await wait(100);
    expect(env.webrtc.connections).toHaveLength(3);
  });

  it("close stops the tracks and closes the connection", async () => {
    // GIVEN a live that plays
    const env = setup();
    await playing(env);
    const connection = connectionAt(env, 0);
    const stream = env.webrtc.streams[0];

    // WHEN it is closed
    env.session.close();

    // THEN the tracks are stopped and out of the stream, the connection is closed, and the session is closed
    expect(connection.tracks).toHaveLength(2);
    expect(connection.tracks.every((track) => track.stopped)).toBe(true);
    expect(stream?.kinds()).toEqual([]);
    expect(connection.closed).toBe(true);
    expect(env.session.snapshot()).toEqual({ status: "closed", stream: null, trouble: "none", troubleSince: null });
    // AND no timer is left: neither the reads of the watch nor the wait for the first data
    expect(vi.getTimerCount()).toBe(0);

    // AND it stays quiet: no new connection, even when the image would have frozen
    await wait(60_000);
    expect(env.webrtc.connections).toHaveLength(1);
  });

  it("a late connected event of a replaced connection does not take the place of the new one's watch", async () => {
    // GIVEN a live that played, lost, and replaced by a new connection that is answered
    const env = setup();
    await playing(env);
    const old = connectionAt(env, 0);
    old.setConnectionState("failed");
    await settle();
    expect(env.webrtc.connections).toHaveLength(2);
    // (a connection counts from 0)
    env.counters.video = 0;
    env.counters.audio = 0;

    // WHEN the old connection says it is connected, late, then the new one is made and the image flows
    old.setConnectionState("connected");
    connect(env, 1);
    await flow(env, 1);

    // THEN the new connection is the one that is watched: it plays
    expect(env.session.snapshot()).toMatchObject({ status: "playing", trouble: "none", troubleSince: null });

    // WHEN its image stops, THEN the watch finds it
    await wait(FROZEN_MS);
    expect(env.session.snapshot()).toMatchObject({ status: "retrying", trouble: "frozen" });
  });

  it("a late track of a replaced connection does not land in the stream", async () => {
    // GIVEN a live that played, lost, and replaced by a new connection that is answered
    const env = setup();
    await playing(env);
    const old = connectionAt(env, 0);
    old.setConnectionState("failed");
    await settle();
    const stream = env.webrtc.streams[0];
    expect(stream?.kinds()).toEqual(["video", "audio"]);

    // WHEN the old connection delivers a track, late
    old.deliverTrack("video");

    // THEN the stream is the one of the new connection, unchanged
    expect(stream?.kinds()).toEqual(["video", "audio"]);
  });

  it("a connection that is made again after a brief disconnection is watched once", async () => {
    // GIVEN a connection that is made, disconnected for a moment, and made again
    const env = setup();
    env.postOffer.mockResolvedValue(WITH_VIDEO);
    env.session.open();
    await settle();
    connect(env, 0);
    connectionAt(env, 0).setConnectionState("disconnected");
    connect(env, 0);

    // WHEN the live is closed
    env.session.close();

    // THEN no timer is left: there was one watch, and it is stopped
    expect(vi.getTimerCount()).toBe(0);
  });

  it("a read that answers after close does not make a closed live play", async () => {
    // GIVEN a connection that is made, and a read of its counter that is slow to answer
    const env = setup();
    const read = deferred<number | null>();
    env.readCounter.mockReturnValueOnce(read.promise);
    env.postOffer.mockResolvedValue(WITH_VIDEO);
    env.session.open();
    await settle();
    connect(env, 0);
    await wait(1_000);

    // WHEN the live is closed, then the read answers with data
    env.session.close();
    read.resolve(10);
    await settle();

    // THEN the session is still closed
    expect(env.session.snapshot()).toEqual({ status: "closed", stream: null, trouble: "none", troubleSince: null });
  });

  it("a close while the answer is being applied leaves no wait for the first data", async () => {
    // GIVEN an answer that the browser is slow to apply
    const env = setup();
    env.webrtc.behavior.holdAnswer = true;
    env.postOffer.mockResolvedValue(WITH_VIDEO);
    env.session.open();
    await settle();

    // WHEN the live is closed, then the browser finishes applying the answer
    env.session.close();
    connectionAt(env, 0).releaseAnswer();
    await settle();

    // THEN no timer was armed for a live that is closed
    expect(vi.getTimerCount()).toBe(0);
    expect(env.session.snapshot().status).toBe("closed");
  });

  it("a close while the offer is being made leaves no wait for the ICE gathering", async () => {
    // GIVEN an offer that the browser is slow to make, and a gathering that would not end
    const env = setup();
    env.webrtc.behavior.holdOffer = true;
    env.webrtc.behavior.gathering = "stuck";
    env.postOffer.mockResolvedValue(WITH_VIDEO);
    env.session.open();
    await settle();

    // WHEN the live is closed, then the browser gives the offer
    env.session.close();
    connectionAt(env, 0).releaseOffer();
    await settle();

    // THEN no timer was armed, and nothing was posted
    expect(vi.getTimerCount()).toBe(0);
    expect(env.postOffer).not.toHaveBeenCalled();
  });

  it("a listener that closes the live when it hears of a trouble is obeyed", async () => {
    // GIVEN a listener that closes the live as soon as it is retrying, and a relay that does not answer
    const env = setup();
    env.postOffer.mockRejectedValue(new TypeError("Failed to fetch"));
    env.session.subscribe(() => {
      if (env.session.snapshot().status === "retrying") {
        env.session.close();
      }
    });

    // WHEN the live opens and fails
    env.session.open();
    await settle();
    await wait(60_000);

    // THEN it closed, and no new try followed
    expect(env.session.snapshot().status).toBe("closed");
    expect(env.postOffer).toHaveBeenCalledTimes(1);
    expect(env.webrtc.connections).toHaveLength(1);
    expect(vi.getTimerCount()).toBe(0);
  });

  it("a listener that closes the live when it hears that it opens is obeyed", async () => {
    // GIVEN a listener that closes the live as soon as it is connecting
    const env = setup();
    env.postOffer.mockResolvedValue(WITH_VIDEO);
    env.session.subscribe(() => {
      if (env.session.snapshot().status === "connecting") {
        env.session.close();
      }
    });

    // WHEN the live opens
    env.session.open();
    await settle();

    // THEN it closed, and no connection was made
    expect(env.session.snapshot().status).toBe("closed");
    expect(env.webrtc.connections).toHaveLength(0);
    expect(vi.getTimerCount()).toBe(0);
  });

  it("a listener that closes the live when it hears that the camera is back is obeyed", async () => {
    // GIVEN a live that is audio only, and a listener that closes it as soon as it is connecting again
    const env = setup();
    await audioOnly(env);
    env.session.subscribe(() => {
      if (env.session.snapshot().status === "connecting") {
        env.session.close();
      }
    });
    const connections = env.webrtc.connections.length;

    // WHEN the camera is back
    env.session.cameraIsBack();
    await settle();

    // THEN it closed, and no new connection was made
    expect(env.session.snapshot().status).toBe("closed");
    expect(env.webrtc.connections).toHaveLength(connections);
    expect(vi.getTimerCount()).toBe(0);
  });

  it("a dependency given as undefined takes its default", () => {
    // GIVEN a browser that has a MediaStream, and a session whose stream maker is undefined
    class BrowserStream {}
    vi.stubGlobal("MediaStream", BrowserStream);
    onTestFinished(() => {
      vi.unstubAllGlobals();
    });
    const webrtc = fakeWebRtc();
    const session = new LiveSession({
      createPeerConnection: webrtc.createPeerConnection,
      postOffer: vi.fn<LiveDeps["postOffer"]>(),
      createStream: undefined,
      readCounter: undefined,
      now: undefined,
    });
    onTestFinished(() => session.close());

    // WHEN it opens
    session.open();

    // THEN its stream is the browser's
    expect(session.snapshot().stream).toBeInstanceOf(BrowserStream);
  });

  it("stops the tracks it left aside too", async () => {
    // GIVEN a live that is audio only, with the stuck video track left out of the stream
    const env = setup();
    await audioOnly(env);
    const connection = connectionAt(env, 1);
    expect(connection.tracks.map((track) => track.kind)).toEqual(["video", "audio"]);

    // WHEN it is closed
    env.session.close();

    // THEN both tracks of the connection are stopped
    expect(connection.tracks.every((track) => track.stopped)).toBe(true);
  });

  it("close cancels the retry that is waiting", async () => {
    // GIVEN a relay that does not answer, and a retry waiting for its 5 s
    const env = setup();
    env.postOffer.mockRejectedValue(new TypeError("Failed to fetch"));
    env.session.open();
    await settle();
    expect(env.postOffer).toHaveBeenCalledTimes(2);

    // WHEN the live is closed
    env.session.close();
    expect(vi.getTimerCount()).toBe(0);
    await wait(60_000);

    // THEN no other try was made, and the session is closed with no trouble
    expect(env.postOffer).toHaveBeenCalledTimes(2);
    expect(env.webrtc.connections).toHaveLength(2);
    expect(env.session.snapshot()).toEqual({ status: "closed", stream: null, trouble: "none", troubleSince: null });
  });

  it("close cancels the wait before the new try of a camera that was not ready", async () => {
    // GIVEN an answer without video, and the 1.5 s wait that follows
    const env = setup();
    env.postOffer.mockResolvedValue(WITHOUT_VIDEO);
    env.session.open();
    await settle();

    // WHEN the live is closed during the wait
    env.session.close();
    expect(vi.getTimerCount()).toBe(0);
    await wait(60_000);

    // THEN there was no second try
    expect(env.webrtc.connections).toHaveLength(1);
    expect(env.postOffer).toHaveBeenCalledTimes(1);
  });

  it("close cancels the wait for the ICE gathering", async () => {
    // GIVEN a gathering that has not ended
    const env = setup();
    env.webrtc.behavior.gathering = "stuck";
    env.postOffer.mockResolvedValue(WITH_VIDEO);
    env.session.open();
    await settle();

    // WHEN the live is closed, and the cap goes by
    env.session.close();
    expect(vi.getTimerCount()).toBe(0);
    await wait(ICE_GATHERING_MAX_MS * 2);

    // THEN the offer was never posted, and the connection is closed
    expect(env.postOffer).not.toHaveBeenCalled();
    expect(connectionAt(env, 0).closed).toBe(true);
  });

  it("drops an answer that comes after close, and closes its connection", async () => {
    // GIVEN an offer posted to a relay that is slow to answer
    const env = setup();
    const answer = deferred<{ sdp: string; video: boolean }>();
    env.postOffer.mockReturnValue(answer.promise);
    env.session.open();
    await settle();

    // WHEN the live is closed, then the answer comes
    env.session.close();
    answer.resolve(WITH_VIDEO);
    await settle();
    expect(vi.getTimerCount()).toBe(0);

    // THEN the answer was not applied, the connection is closed, and the session is still closed
    const connection = connectionAt(env, 0);
    expect(connection.remoteDescription).toBeNull();
    expect(connection.closed).toBe(true);
    expect(env.session.snapshot().status).toBe("closed");
  });

  it("drops the answer of an older try once a newer one began, so that never two connections live", async () => {
    // GIVEN a first opening whose answer is slow, closed, then a second opening that is answered
    const env = setup();
    const slow = deferred<{ sdp: string; video: boolean }>();
    env.postOffer.mockReturnValueOnce(slow.promise).mockResolvedValue(WITH_VIDEO);
    env.session.open();
    await settle();
    env.session.close();
    env.session.open();
    await settle();
    connect(env, 1);
    await flow(env, 1);
    expect(env.session.snapshot().status).toBe("playing");

    // WHEN the old answer comes at last
    slow.resolve(WITH_VIDEO);
    await settle();

    // THEN it was dropped: the old connection is closed and got no answer, the new one plays on, in its own stream
    expect(connectionAt(env, 0).remoteDescription).toBeNull();
    expect(connectionAt(env, 0).closed).toBe(true);
    expect(connectionAt(env, 1).closed).toBe(false);
    expect(env.session.snapshot().status).toBe("playing");
    expect(env.webrtc.streams[0]?.kinds()).toEqual([]);
    expect(env.webrtc.streams[1]?.kinds()).toEqual(["video", "audio"]);
  });

  it("opening a session that is open changes nothing", async () => {
    // GIVEN a live that plays
    const env = setup();
    await playing(env);

    // WHEN it is opened again
    env.session.open();
    await settle();

    // THEN there is still one connection, and it plays
    expect(env.webrtc.connections).toHaveLength(1);
    expect(env.session.snapshot().status).toBe("playing");
  });

  it("opens again after a close, with a new stream", async () => {
    // GIVEN a live that was closed
    const env = setup();
    await playing(env);
    env.session.close();

    // WHEN it is opened again
    env.postOffer.mockResolvedValue(WITH_VIDEO);
    env.session.open();
    await settle();
    connect(env, 1);
    await flow(env, 1);

    // THEN it plays on a new connection and a new stream
    expect(env.session.snapshot()).toMatchObject({ status: "playing", trouble: "none", troubleSince: null });
    expect(env.webrtc.streams).toHaveLength(2);
    expect(env.session.snapshot().stream).toBe(env.webrtc.streams[1]);
  });

  it("closing a session that was never opened changes nothing", () => {
    // GIVEN a session that was not opened, and a listener
    const env = setup();
    const listener = vi.fn<() => void>();
    env.session.subscribe(listener);

    // WHEN it is closed
    env.session.close();

    // THEN it is still idle, and nobody was told
    expect(env.session.snapshot().status).toBe("idle");
    expect(listener).not.toHaveBeenCalled();
  });

  it("camera back while audio only reopens with video", async () => {
    // GIVEN a live that is audio only, and a camera that works again
    const env = setup();
    await audioOnly(env);
    env.postOffer.mockResolvedValue(WITH_VIDEO);

    // WHEN the app says the camera is back
    env.session.cameraIsBack();

    // THEN the live is connecting again, the audio-only connection is closed, and a new one is made
    expect(env.session.snapshot()).toMatchObject({ status: "connecting", trouble: "none", troubleSince: null });
    expect(connectionAt(env, 1).closed).toBe(true);
    await settle();
    expect(env.webrtc.connections).toHaveLength(3);

    // WHEN the new connection is made and the image flows
    connect(env, 2);
    await flow(env, 1);

    // THEN it plays with the image and the sound, in the same stream
    expect(env.session.snapshot()).toMatchObject({ status: "playing", trouble: "none", troubleSince: null });
    expect(env.webrtc.streams).toHaveLength(1);
    expect(env.webrtc.streams[0]?.kinds()).toEqual(["video", "audio"]);
  });

  it("camera back allows the retry of a camera that is not ready again", async () => {
    // GIVEN a live that is audio only, and a camera that is not free at the first answer, free at the second
    const env = setup();
    await audioOnly(env);
    env.postOffer.mockResolvedValueOnce(WITHOUT_VIDEO).mockResolvedValue(WITH_VIDEO);

    // WHEN the app says the camera is back
    env.session.cameraIsBack();
    await settle();
    expect(env.webrtc.connections).toHaveLength(3);
    await wait(NO_VIDEO_RETRY_DELAY_MS);

    // THEN a fourth connection retried once, with a new offer
    expect(env.webrtc.connections).toHaveLength(4);
    expect(new Set(offersPosted(env)).size).toBe(4);
  });

  it.each(["connecting", "playing", "retrying", "closed", "idle"] as const)(
    "camera back does nothing when the status is %s",
    async (status) => {
      // GIVEN a session in that status
      const env = setup();
      if (status === "connecting") {
        env.postOffer.mockResolvedValue(WITH_VIDEO);
        env.session.open();
      } else if (status === "playing") {
        await playing(env);
      } else if (status === "retrying") {
        env.postOffer.mockRejectedValue(new TypeError("Failed to fetch"));
        env.session.open();
        await settle();
      } else if (status === "closed") {
        await playing(env);
        env.session.close();
      }
      expect(env.session.snapshot().status).toBe(status);
      const connections = env.webrtc.connections.length;

      // WHEN the app says the camera is back
      env.session.cameraIsBack();
      await settle();

      // THEN nothing changed
      expect(env.session.snapshot().status).toBe(status);
      expect(env.webrtc.connections).toHaveLength(connections);
    },
  );

  it("tells its listeners at each change, and only then", async () => {
    // GIVEN a listener on a session
    const env = setup();
    const listener = vi.fn<() => void>();
    const unsubscribe = env.session.subscribe(listener);
    env.postOffer.mockResolvedValue(WITH_VIDEO);

    // WHEN the live opens, then plays
    env.session.open();
    expect(listener).toHaveBeenCalledTimes(1);
    const connecting = env.session.snapshot();
    await settle();
    expect(listener).toHaveBeenCalledTimes(1);
    expect(env.session.snapshot()).toBe(connecting);
    connect(env, 0);
    await flow(env, 3);

    // THEN it was told once more, for the change to playing, and the same snapshot is given until something changes
    expect(listener).toHaveBeenCalledTimes(2);
    expect(env.session.snapshot()).toBe(env.session.snapshot());

    // WHEN it stops listening, and the live closes
    unsubscribe();
    env.session.close();

    // THEN it hears nothing more
    expect(listener).toHaveBeenCalledTimes(2);
  });
});

describe("defaultLiveDeps", () => {
  /** An address for the requests of the tests: a `Request` refuses a relative address outside a browser. */
  const TEST_BASE_URL = "http://marmotte.test";
  const fetchMock = vi.fn<typeof fetch>();
  let previousConfig: ReturnType<typeof client.getConfig>;

  beforeEach(() => {
    // The offer has its own `fetch` (longer timeout), made on the `fetch` of the page: the test replaces that one.
    vi.stubGlobal("fetch", fetchMock);
    previousConfig = client.getConfig();
    configureApiClient();
    client.setConfig({ baseUrl: TEST_BASE_URL });
  });

  afterEach(() => {
    client.setConfig({ baseUrl: previousConfig.baseUrl, fetch: previousConfig.fetch });
    fetchMock.mockReset();
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it("posts the offer to the relay and gives its answer", async () => {
    // GIVEN a relay that answers with video
    fetchMock.mockResolvedValue(Response.json({ sdp: "the answer", video: true }));

    // WHEN the offer is posted
    const answer = await defaultLiveDeps().postOffer("the offer");

    // THEN the answer is the relay's, and the request was the offer in a POST to the relay
    expect(answer).toEqual({ sdp: "the answer", video: true });
    const [input] = fetchMock.mock.calls[0] ?? [];
    expect(input).toBeInstanceOf(Request);
    const request = input as Request;
    expect(request.method).toBe("POST");
    expect(new URL(request.url).pathname).toBe("/api/live/offer");
    expect(await request.json()).toEqual({ sdp: "the offer" });
  });

  it("gives the offer 25 s, not the 8 s of the other requests", async () => {
    // GIVEN a spy on the timeout of the requests
    const timeout = vi.spyOn(AbortSignal, "timeout");
    fetchMock.mockResolvedValue(Response.json({ sdp: "the answer", video: false }));

    // WHEN the offer is posted
    await defaultLiveDeps().postOffer("the offer");

    // THEN the timeout of the offer was asked, and the one of the other requests was not
    expect(timeout).toHaveBeenCalledWith(OFFER_TIMEOUT_MS);
    expect(timeout).not.toHaveBeenCalledWith(REQUEST_TIMEOUT_MS);
  });

  it("fails with an ApiRefusal when the relay refuses", async () => {
    // GIVEN a relay that cannot reach go2rtc
    fetchMock.mockResolvedValue(
      Response.json({ detail: "No video server.", code: "live_unavailable" }, { status: 503 }),
    );

    // WHEN the offer is posted
    const error = await defaultLiveDeps()
      .postOffer("the offer")
      .catch((caught: unknown) => caught);

    // THEN it fails with the refusal
    expect(error).toBeInstanceOf(ApiRefusal);
    expect(error).toMatchObject({ status: 503, code: "live_unavailable" });
  });

  it.each([
    ["an empty object", {}],
    ["a video that is not a boolean", { sdp: "x", video: "yes" }],
    ["no sdp", { video: true }],
  ])("refuses an answer that is not the relay's: %s", async (_name, body) => {
    // GIVEN a server that answers 200 with something else (the app's own page behind a proxy, say)
    fetchMock.mockResolvedValue(Response.json(body));

    // WHEN the offer is posted
    // THEN it fails, rather than telling the session there is no video
    await expect(defaultLiveDeps().postOffer("the offer")).rejects.toThrow();
  });

  it("creates the connection and the stream of the browser", () => {
    // GIVEN a browser that has WebRTC
    const created: unknown[] = [];
    vi.stubGlobal(
      "RTCPeerConnection",
      class {
        constructor(config: RTCConfiguration) {
          created.push(config);
        }
      },
    );
    vi.stubGlobal("MediaStream", class {});

    // WHEN the default dependencies make a connection and a stream
    const deps = defaultLiveDeps();
    const connection = deps.createPeerConnection({ iceServers: [] });
    const stream = deps.createStream?.();

    // THEN they are the browser's, and the connection got its configuration
    expect(connection).toBeInstanceOf(globalThis.RTCPeerConnection);
    expect(stream).toBeInstanceOf(globalThis.MediaStream);
    expect(created).toEqual([{ iceServers: [] }]);
  });
});
