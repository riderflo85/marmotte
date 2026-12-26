import { afterEach, beforeEach, describe, expect, it, onTestFinished, vi, type Mock } from "vitest";

import { FakePeerConnection, fakeBehavior } from "../test/fakeWebRtc.ts";
import { FROZEN_MS, ProgressWatch, readReceivedCounter } from "./progress.ts";

/** The instant the fake clock starts at (a test only reads differences). */
const START = new Date("2026-12-09T10:00:00Z");

/** A watch that reads `read`, started, and stopped at the end of the test (it keeps an interval). */
function startedWatch(read: () => Promise<number | null>): { watch: ProgressWatch; onFrozen: Mock<() => void> } {
  const onFrozen = vi.fn<() => void>();
  const watch = new ProgressWatch(read, onFrozen, () => Date.now());
  watch.start();
  onTestFinished(() => watch.stop());
  return { watch, onFrozen };
}

describe("ProgressWatch", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.setSystemTime(START);
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("calls an image frozen after 3 s", () => {
    // THEN the delay is the one of the rules of the live
    expect(FROZEN_MS).toBe(3_000);
  });

  it("growing counter is not frozen", async () => {
    // GIVEN a counter that grows at each second
    let counter = 0;
    const { onFrozen } = startedWatch(() => Promise.resolve((counter += 25)));

    // WHEN 30 s go by
    await vi.advanceTimersByTimeAsync(30_000);

    // THEN the image is never frozen
    expect(onFrozen).not.toHaveBeenCalled();
  });

  it("counter unchanged for 3 s calls onFrozen once", async () => {
    // GIVEN a counter that does not move
    const { onFrozen } = startedWatch(() => Promise.resolve(42));

    // WHEN 2.9 s go by, THEN it is not frozen yet
    await vi.advanceTimersByTimeAsync(FROZEN_MS - 100);
    expect(onFrozen).not.toHaveBeenCalled();

    // WHEN it reaches 3 s, THEN it is frozen
    await vi.advanceTimersByTimeAsync(100);
    expect(onFrozen).toHaveBeenCalledTimes(1);

    // WHEN more time goes by, THEN onFrozen is not called again
    await vi.advanceTimersByTimeAsync(20_000);
    expect(onFrozen).toHaveBeenCalledTimes(1);
  });

  it("counts the 3 s from the last change of the counter", async () => {
    // GIVEN a counter that moves for 5 s, then stops
    let counter = 0;
    const { onFrozen } = startedWatch(() => {
      if (Date.now() - START.getTime() <= 5_000) {
        counter += 1;
      }
      return Promise.resolve(counter);
    });
    await vi.advanceTimersByTimeAsync(5_000);

    // WHEN it stays still for 2.9 s, THEN it is not frozen
    await vi.advanceTimersByTimeAsync(FROZEN_MS - 100);
    expect(onFrozen).not.toHaveBeenCalled();

    // WHEN it reaches 3 s without a change, THEN it is
    await vi.advanceTimersByTimeAsync(100);
    expect(onFrozen).toHaveBeenCalledTimes(1);
  });

  it("reads the counter once a second", async () => {
    // GIVEN a watch on a counter
    const read = vi.fn<() => Promise<number>>().mockResolvedValue(1);
    startedWatch(read);

    // WHEN 5.5 s go by
    await vi.advanceTimersByTimeAsync(5_500);

    // THEN it was read 5 times
    expect(read).toHaveBeenCalledTimes(5);
  });

  it("a counter that could never be read is never frozen", async () => {
    // GIVEN a counter the browser gives no number for
    const { onFrozen } = startedWatch(() => Promise.resolve(null));

    // WHEN 30 s go by
    await vi.advanceTimersByTimeAsync(30_000);

    // THEN it is not frozen: nothing was measured
    expect(onFrozen).not.toHaveBeenCalled();
  });

  it("a read that fails tells nothing either, and the failure is not left unhandled", async () => {
    // GIVEN a counter that cannot be read (the connection is gone)
    const { onFrozen } = startedWatch(() => Promise.reject(new DOMException("Closed.", "InvalidStateError")));

    // WHEN 30 s go by
    await vi.advanceTimersByTimeAsync(30_000);

    // THEN it is not frozen
    expect(onFrozen).not.toHaveBeenCalled();
  });

  it("counts the 3 s again from the first number that follows a read with no number", async () => {
    // GIVEN a counter with no number for 5 s, then a number that does not move
    let counter: number | null = null;
    const { onFrozen } = startedWatch(() => Promise.resolve(counter));
    await vi.advanceTimersByTimeAsync(5_000);
    counter = 42;

    // WHEN the number is first read, THEN the 3 s start from that read, not from the start of the watch
    await vi.advanceTimersByTimeAsync(1_000);
    await vi.advanceTimersByTimeAsync(FROZEN_MS - 100);
    expect(onFrozen).not.toHaveBeenCalled();

    // WHEN it stays still for 3 s, THEN it is frozen
    await vi.advanceTimersByTimeAsync(100);
    expect(onFrozen).toHaveBeenCalledTimes(1);
  });

  it("a counter that can no longer be read is frozen 3 s after its last change", async () => {
    // GIVEN a counter that moves for 5 s, then gives no number any more
    let counter: number | null = 0;
    const { onFrozen } = startedWatch(() => Promise.resolve(counter === null ? null : (counter += 1)));
    await vi.advanceTimersByTimeAsync(5_000);
    counter = null;

    // WHEN 2.9 s go by, THEN it is not frozen yet
    await vi.advanceTimersByTimeAsync(FROZEN_MS - 100);
    expect(onFrozen).not.toHaveBeenCalled();

    // WHEN 3 s have gone by, THEN it is, once
    await vi.advanceTimersByTimeAsync(100);
    expect(onFrozen).toHaveBeenCalledTimes(1);
    await vi.advanceTimersByTimeAsync(20_000);
    expect(onFrozen).toHaveBeenCalledTimes(1);
  });

  it("a counter that moves is not frozen when some reads give no number", async () => {
    // GIVEN a counter that moves, and that can be read one time out of two
    let reads = 0;
    const { onFrozen } = startedWatch(() => Promise.resolve((reads += 1) % 2 === 0 ? null : reads));

    // WHEN 30 s go by
    await vi.advanceTimersByTimeAsync(30_000);

    // THEN it is never frozen
    expect(onFrozen).not.toHaveBeenCalled();
  });

  it("a read that never answers is frozen 3 s after the last change of the counter", async () => {
    // GIVEN a counter that moves for 5 s, then a read that never answers
    let counter = 0;
    let stuck = false;
    const read = vi.fn(() => (stuck ? new Promise<number>(() => {}) : Promise.resolve((counter += 1))));
    const { onFrozen } = startedWatch(read);
    await vi.advanceTimersByTimeAsync(5_000);
    stuck = true;

    // WHEN 2.9 s go by, THEN it is not frozen yet
    await vi.advanceTimersByTimeAsync(FROZEN_MS - 100);
    expect(onFrozen).not.toHaveBeenCalled();

    // WHEN 3 s have gone by, THEN it is, and the stuck read was not doubled
    await vi.advanceTimersByTimeAsync(100);
    expect(onFrozen).toHaveBeenCalledTimes(1);
    expect(read).toHaveBeenCalledTimes(6);
  });

  it("a read that never answers before any number is not frozen", async () => {
    // GIVEN a first read that never answers
    const { onFrozen } = startedWatch(() => new Promise(() => {}));

    // WHEN 30 s go by
    await vi.advanceTimersByTimeAsync(30_000);

    // THEN it is not frozen: nothing was measured
    expect(onFrozen).not.toHaveBeenCalled();
  });

  it("can freeze again after the counter moved again", async () => {
    // GIVEN a counter that froze
    let counter = 1;
    const { onFrozen } = startedWatch(() => Promise.resolve(counter));
    await vi.advanceTimersByTimeAsync(FROZEN_MS);
    expect(onFrozen).toHaveBeenCalledTimes(1);

    // WHEN it moves again, then stops once more
    counter = 2;
    await vi.advanceTimersByTimeAsync(1_000);
    await vi.advanceTimersByTimeAsync(FROZEN_MS);

    // THEN onFrozen is called a second time
    expect(onFrozen).toHaveBeenCalledTimes(2);
  });

  it("stops reading when it is stopped", async () => {
    // GIVEN a started watch on a counter that does not move
    const read = vi.fn<() => Promise<number>>().mockResolvedValue(1);
    const { watch, onFrozen } = startedWatch(read);
    await vi.advanceTimersByTimeAsync(1_000);
    expect(read).toHaveBeenCalledTimes(1);

    // WHEN it is stopped
    watch.stop();
    await vi.advanceTimersByTimeAsync(60_000);

    // THEN nothing was read again and nothing was called
    expect(read).toHaveBeenCalledTimes(1);
    expect(onFrozen).not.toHaveBeenCalled();
  });

  it("ignores a read that answers after it was stopped", async () => {
    // GIVEN a read that answers late, on a counter that does not move
    let answer: (value: number) => void = () => {};
    const read = (): Promise<number> =>
      new Promise((resolve) => {
        answer = resolve;
      });
    const { watch, onFrozen } = startedWatch(read);
    await vi.advanceTimersByTimeAsync(FROZEN_MS);

    // WHEN the watch is stopped and the pending read answers afterwards
    watch.stop();
    answer(1);
    await vi.advanceTimersByTimeAsync(0);

    // THEN nothing is called
    expect(onFrozen).not.toHaveBeenCalled();
  });

  it("can start again after it was stopped, from a clean count", async () => {
    // GIVEN a watch that froze, then was stopped
    const { watch, onFrozen } = startedWatch(() => Promise.resolve(7));
    await vi.advanceTimersByTimeAsync(FROZEN_MS);
    expect(onFrozen).toHaveBeenCalledTimes(1);
    watch.stop();

    // WHEN it starts again
    watch.start();
    await vi.advanceTimersByTimeAsync(FROZEN_MS - 100);

    // THEN it does not freeze before 3 s, and does at 3 s
    expect(onFrozen).toHaveBeenCalledTimes(1);
    await vi.advanceTimersByTimeAsync(100);
    expect(onFrozen).toHaveBeenCalledTimes(2);
  });

  it("starting a started watch changes nothing", async () => {
    // GIVEN a watch that is started twice
    const read = vi.fn<() => Promise<number>>().mockResolvedValue(1);
    const { watch } = startedWatch(read);
    watch.start();

    // WHEN 3.5 s go by
    await vi.advanceTimersByTimeAsync(3_500);

    // THEN there is one read a second, not two
    expect(read).toHaveBeenCalledTimes(3);
  });
});

describe("readReceivedCounter", () => {
  /** A connection whose statistics are `stats`, as the type the function asks for. */
  function connectionWith(stats: Record<string, unknown>[]): RTCPeerConnection {
    const connection = new FakePeerConnection({}, 1, fakeBehavior());
    connection.stats = stats;
    return connection.asPeerConnection();
  }

  it("gives the frames decoded of the video", async () => {
    // GIVEN the statistics of a connection that receives an image and a sound
    const connection = connectionWith([
      { type: "inbound-rtp", kind: "video", framesDecoded: 120, bytesReceived: 90_000 },
      { type: "inbound-rtp", kind: "audio", bytesReceived: 4_000 },
    ]);

    // WHEN the video counter is read
    // THEN it is the frames decoded
    expect(await readReceivedCounter(connection, "video")).toBe(120);
  });

  it("gives the bytes received of the sound", async () => {
    // GIVEN the same statistics
    const connection = connectionWith([
      { type: "inbound-rtp", kind: "video", framesDecoded: 120, bytesReceived: 90_000 },
      { type: "inbound-rtp", kind: "audio", bytesReceived: 4_000 },
    ]);

    // WHEN the sound counter is read
    // THEN it is the bytes received of the sound, not of the video
    expect(await readReceivedCounter(connection, "audio")).toBe(4_000);
  });

  it("ignores what does not come in", async () => {
    // GIVEN statistics of what the phone sends and of the network path
    const connection = connectionWith([
      { type: "outbound-rtp", kind: "video", framesEncoded: 50, bytesSent: 1_000 },
      { type: "candidate-pair", bytesReceived: 777 },
      { type: "transport", bytesReceived: 888 },
    ]);

    // WHEN the counters are read
    // THEN there is no number: nothing comes in that can be counted
    expect(await readReceivedCounter(connection, "video")).toBeNull();
    expect(await readReceivedCounter(connection, "audio")).toBeNull();
  });

  it("gives null when there is no stream of that kind yet", async () => {
    // GIVEN a connection that has only a sound stream
    const connection = connectionWith([{ type: "inbound-rtp", kind: "audio", bytesReceived: 10 }]);

    // WHEN the video counter is read
    // THEN there is no number
    expect(await readReceivedCounter(connection, "video")).toBeNull();
  });

  it("gives null when the browser leaves the field out", async () => {
    // GIVEN a video stream with no frame field (and a sound stream with no byte field)
    const connection = connectionWith([
      { type: "inbound-rtp", kind: "video" },
      { type: "inbound-rtp", kind: "audio" },
    ]);

    // WHEN the counters are read
    // THEN there is no number, which is not 0: a freeze must not be guessed from a missing field
    expect(await readReceivedCounter(connection, "video")).toBeNull();
    expect(await readReceivedCounter(connection, "audio")).toBeNull();
  });

  it("gives 0 for a stream that has received nothing yet", async () => {
    // GIVEN a video stream that reports 0 frames decoded
    const connection = connectionWith([{ type: "inbound-rtp", kind: "video", framesDecoded: 0 }]);

    // WHEN the video counter is read
    // THEN it is 0: a number, not a missing one
    expect(await readReceivedCounter(connection, "video")).toBe(0);
  });

  it("falls back on the frames received when the browser gives no frames decoded", async () => {
    // GIVEN a video stream with only the frames received
    const connection = connectionWith([{ type: "inbound-rtp", kind: "video", framesReceived: 33 }]);

    // WHEN the video counter is read
    // THEN it is the frames received
    expect(await readReceivedCounter(connection, "video")).toBe(33);
  });

  it("prefers the frames decoded to the frames received", async () => {
    // GIVEN a video stream with both
    const connection = connectionWith([{ type: "inbound-rtp", kind: "video", framesDecoded: 30, framesReceived: 33 }]);

    // WHEN the video counter is read
    // THEN it is the frames decoded
    expect(await readReceivedCounter(connection, "video")).toBe(30);
  });

  it("adds up the streams of one kind", async () => {
    // GIVEN two video streams (the source restarted)
    const connection = connectionWith([
      { type: "inbound-rtp", kind: "video", framesDecoded: 10 },
      { type: "inbound-rtp", kind: "video", framesDecoded: 5 },
    ]);

    // WHEN the video counter is read
    // THEN it is the sum
    expect(await readReceivedCounter(connection, "video")).toBe(15);
  });
});
