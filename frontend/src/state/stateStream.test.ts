import { QueryClient } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, onTestFinished, vi } from "vitest";

import { onNotPaired } from "../api/client.ts";
import { getState } from "../api/generated";
import { getNestQueryKey, getStateQueryKey } from "../api/generated/@tanstack/react-query.gen";
import { useFakeApi } from "../test/fakeApi.ts";
import { fakeEventSources, FakeEventSource } from "../test/fakeEventSource.ts";
import { makePhone, makeState } from "../test/stateFixture.ts";
import {
  CLOSED_RETRY_MS,
  isOldState,
  isReconnecting,
  SSE_SILENCE_MS,
  StateStream,
  type StreamSnapshot,
  SUSPENDED_GAP_MS,
} from "./stateStream.ts";

/** The instant the fake clock starts at (a test only reads differences). */
const START = new Date("2026-12-09T10:00:00Z");

/** A stream on fake sources, started, and stopped at the end of the test (it keeps an interval). */
function startedStream(): { stream: StateStream; queryClient: QueryClient; instances: FakeEventSource[] } {
  const queryClient = new QueryClient();
  const sources = fakeEventSources();
  const stream = new StateStream(queryClient, { createEventSource: sources.create, now: () => Date.now() });
  stream.start();
  onTestFinished(() => stream.stop());
  return { stream, queryClient, instances: sources.instances };
}

describe("StateStream", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.setSystemTime(START);
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("opens the stream of states", () => {
    // GIVEN a stream that was not started
    const queryClient = new QueryClient();
    const sources = fakeEventSources();
    const stream = new StateStream(queryClient, { createEventSource: sources.create });

    // THEN it opened nothing
    expect(sources.instances).toHaveLength(0);

    // WHEN it starts
    stream.start();
    onTestFinished(() => stream.stop());

    // THEN it opened the address of the stream of the babyphone
    expect(sources.instances.map((source) => source.url)).toEqual(["/api/state/events"]);
  });

  it("writes each message into the cache with its time", () => {
    // GIVEN a started stream
    const { queryClient, instances } = startedStream();
    const first = makeState({ mode: "sieste", service: "sieste" });
    const second = makeState({ mode: "silent", service: "silent" });

    // WHEN a message arrives
    instances[0]!.emit(first);

    // THEN the cache holds the state, stamped with the time of the message
    expect(queryClient.getQueryData(getStateQueryKey())).toEqual(first);
    expect(queryClient.getQueryState(getStateQueryKey())?.dataUpdatedAt).toBe(START.getTime());

    // WHEN another one arrives 7 s later
    vi.advanceTimersByTime(7_000);
    instances[0]!.emit(second);

    // THEN the cache holds the new state and its time
    expect(queryClient.getQueryData(getStateQueryKey())).toEqual(second);
    expect(queryClient.getQueryState(getStateQueryKey())?.dataUpdatedAt).toBe(START.getTime() + 7_000);
  });

  it("is not reached until the first message", () => {
    // GIVEN a started stream that heard nothing
    const { stream, instances } = startedStream();

    // THEN it is connecting, and the babyphone was never reached
    expect(stream.snapshot()).toEqual({ status: "connecting", lastMessageAt: null, reachedSinceOpening: false });

    // WHEN the first message arrives
    vi.advanceTimersByTime(3_000);
    instances[0]!.emit(makeState());

    // THEN it is live, with the time of the message, and the babyphone was reached
    expect(stream.snapshot()).toEqual({
      status: "live",
      lastMessageAt: START.getTime() + 3_000,
      reachedSinceOpening: true,
    });
  });

  it("a message every 15 s keeps it live", () => {
    // GIVEN a stream that received its first message
    const { stream, instances } = startedStream();
    instances[0]!.emit(makeState());

    // WHEN a message arrives every 15 s for 2 min
    for (let beat = 0; beat < 8; beat++) {
      vi.advanceTimersByTime(15_000);
      instances[0]!.emit(makeState());
    }

    // THEN it is still live, on the same source
    expect(stream.snapshot().status).toBe("live");
    expect(instances).toHaveLength(1);
  });

  it("20 s without message makes it silent and opens a new EventSource", () => {
    // GIVEN a live stream
    const { stream, instances } = startedStream();
    instances[0]!.emit(makeState());

    // WHEN 19.9 s pass without a message
    vi.advanceTimersByTime(SSE_SILENCE_MS - 100);

    // THEN it is still live, on its only source
    expect(stream.snapshot().status).toBe("live");
    expect(instances).toHaveLength(1);

    // WHEN the 20 s are over
    vi.advanceTimersByTime(100);

    // THEN it is silent, the first source is closed and a new one is open
    expect(stream.snapshot().status).toBe("silent");
    expect(instances).toHaveLength(2);
    expect(instances[0]!.readyState).toBe(FakeEventSource.CLOSED);
    expect(instances[1]!.readyState).not.toBe(FakeEventSource.CLOSED);
    // the babyphone was reached before, the last contact is still known
    expect(stream.snapshot().reachedSinceOpening).toBe(true);
    expect(stream.snapshot().lastMessageAt).toBe(START.getTime());
  });

  it("is live again at the first message of the new source", () => {
    // GIVEN a silent stream, with its new source, that heard a state before
    const { stream, queryClient, instances } = startedStream();
    const before = makeState({ mode: "sieste", service: "sieste" });
    instances[0]!.emit(before);
    vi.advanceTimersByTime(SSE_SILENCE_MS);
    const silent = stream.snapshot();
    expect(silent.status).toBe("silent");

    // WHEN the old source (closed) still delivers a message it had queued
    instances[0]!.deliverLate(makeState({ mode: "maintenance" }));

    // THEN nothing changed: the cache keeps the state it had, and the snapshot is the same
    expect(queryClient.getQueryData(getStateQueryKey())).toEqual(before);
    expect(stream.snapshot()).toBe(silent);

    // WHEN the new source delivers a message
    instances[1]!.emit(makeState());

    // THEN it is live again
    expect(stream.snapshot().status).toBe("live");
  });

  it("opens a new source every 20 s while it stays silent", () => {
    // GIVEN a stream that heard nothing since it started
    const { stream, instances } = startedStream();

    // WHEN 20 s pass, then 20 s more
    vi.advanceTimersByTime(SSE_SILENCE_MS);
    vi.advanceTimersByTime(SSE_SILENCE_MS);

    // THEN it is silent, and has opened a new source each time
    expect(stream.snapshot().status).toBe("silent");
    expect(stream.snapshot().reachedSinceOpening).toBe(false);
    expect(instances).toHaveLength(3);
  });

  it("reopens a closed source after 3 s", async () => {
    // GIVEN a stream whose source the browser gave up on (nginx answered 502: the source is closed for good)
    const { instances } = startedStream();
    instances[0]!.fail();

    // WHEN 2 s pass
    await vi.advanceTimersByTimeAsync(CLOSED_RETRY_MS - 1_000);

    // THEN it waits: a web service that is restarting gets a moment, the source is not replaced at once
    expect(instances).toHaveLength(1);

    // WHEN the 3 s since the source was opened are over
    await vi.advanceTimersByTimeAsync(1_000);

    // THEN a new source is open
    expect(instances).toHaveLength(2);
    expect(instances[1]!.url).toBe("/api/state/events");

    // WHEN that one fails as well, and 3 s pass
    instances[1]!.fail();
    await vi.advanceTimersByTimeAsync(CLOSED_RETRY_MS);

    // THEN it is replaced in turn, 3 s after it opened
    expect(instances).toHaveLength(3);
  });

  it("still tells the silence 20 s after the last message while it reopens closed sources", async () => {
    // GIVEN a live stream whose source then fails for good
    const { stream, instances } = startedStream();
    instances[0]!.emit(makeState());
    instances[0]!.fail();

    // WHEN 3 s pass
    await vi.advanceTimersByTimeAsync(CLOSED_RETRY_MS);

    // THEN a new source is open, and the status and the last message are untouched
    expect(instances).toHaveLength(2);
    expect(stream.snapshot()).toEqual({ status: "live", lastMessageAt: START.getTime(), reachedSinceOpening: true });

    // WHEN the 20 s since the last message are not quite over
    await vi.advanceTimersByTimeAsync(SSE_SILENCE_MS - CLOSED_RETRY_MS - 100);

    // THEN it is still live
    expect(stream.snapshot().status).toBe("live");

    // WHEN they are over
    await vi.advanceTimersByTimeAsync(100);

    // THEN it is silent, with the last message still known (the reopening did not restart the count)
    expect(stream.snapshot()).toEqual({ status: "silent", lastMessageAt: START.getTime(), reachedSinceOpening: true });
  });

  it("leaves a source that is connecting to the browser until the silence", () => {
    // GIVEN a stream whose source lost its connection: the browser is connecting it again by itself
    const { stream, instances } = startedStream();
    instances[0]!.emit(makeState());
    instances[0]!.readyState = FakeEventSource.CONNECTING;

    // WHEN 19.9 s pass
    vi.advanceTimersByTime(SSE_SILENCE_MS - 100);

    // THEN the source is not replaced
    expect(instances).toHaveLength(1);
    expect(stream.snapshot().status).toBe("live");

    // WHEN the 20 s are over
    vi.advanceTimersByTime(100);

    // THEN the silence replaces it, as before
    expect(instances).toHaveLength(2);
    expect(stream.snapshot().status).toBe("silent");
  });

  it("restarting the silence clock gives 20 s again", () => {
    // GIVEN a stream whose last message is 15 s old
    const { stream, instances } = startedStream();
    instances[0]!.emit(makeState());
    vi.advanceTimersByTime(15_000);

    // WHEN the clock restarts, and 19.9 s pass
    stream.restartSilenceClock();
    vi.advanceTimersByTime(SSE_SILENCE_MS - 100);

    // THEN it is not silent yet (20 s after the last message would have been 5 s ago), and waits for a message
    // on the source opened by the restart
    expect(stream.snapshot().status).toBe("connecting");
    expect(instances).toHaveLength(2);

    // WHEN the 20 s since the restart are over
    vi.advanceTimersByTime(100);

    // THEN it is silent, with yet another source
    expect(stream.snapshot().status).toBe("silent");
    expect(instances).toHaveLength(3);
  });

  it("restarting the silence clock keeps what was learnt of the babyphone", () => {
    // GIVEN a live stream
    const { stream, instances } = startedStream();
    instances[0]!.emit(makeState());

    // WHEN the clock restarts
    stream.restartSilenceClock();

    // THEN the babyphone still counts as reached, and its last contact is known
    expect(stream.snapshot().reachedSinceOpening).toBe(true);
    expect(stream.snapshot().lastMessageAt).toBe(START.getTime());
  });

  it("restarting the silence clock opens a new source if the browser gave up on the first", () => {
    // GIVEN a source that failed for good
    const { stream, instances } = startedStream();
    instances[0]!.fail();

    // WHEN the clock restarts
    stream.restartSilenceClock();

    // THEN a new source is open
    expect(instances).toHaveLength(2);
    expect(instances[1]!.readyState).not.toBe(FakeEventSource.CLOSED);
  });

  it("restarting the silence clock replaces the source even if it looks open, and is live at its first message", () => {
    // GIVEN a live stream on a source that looks open
    const { stream, queryClient, instances } = startedStream();
    const before = makeState({ mode: "sieste", service: "sieste" });
    instances[0]!.emit(before);
    expect(instances[0]!.readyState).toBe(FakeEventSource.OPEN);

    // WHEN the clock restarts
    vi.advanceTimersByTime(4_000);
    stream.restartSilenceClock();

    // THEN the old source is closed, a new one is open, and the stream waits for a message
    expect(instances).toHaveLength(2);
    expect(instances[0]!.readyState).toBe(FakeEventSource.CLOSED);
    expect(instances[1]!.readyState).not.toBe(FakeEventSource.CLOSED);
    const waiting = stream.snapshot();
    expect(waiting.status).toBe("connecting");

    // WHEN the old source still delivers a message it had queued
    instances[0]!.deliverLate(makeState({ mode: "maintenance" }));

    // THEN it is ignored: the cache keeps its state, and the last message and the status are the same
    expect(queryClient.getQueryData(getStateQueryKey())).toEqual(before);
    expect(stream.snapshot()).toBe(waiting);
    expect(stream.snapshot().lastMessageAt).toBe(START.getTime());

    // WHEN the new source sends the state it gives at the connection
    instances[1]!.emit(makeState());

    // THEN the stream is live again, with the time of that message
    expect(stream.snapshot().status).toBe("live");
    expect(stream.snapshot().lastMessageAt).toBe(START.getTime() + 4_000);
  });

  it("restarting the silence clock does nothing before the stream starts", () => {
    // GIVEN a stream that was not started
    const sources = fakeEventSources();
    const stream = new StateStream(new QueryClient(), { createEventSource: sources.create });

    // WHEN the clock restarts
    stream.restartSilenceClock();

    // THEN no source was opened
    expect(sources.instances).toHaveLength(0);
  });

  it("stop closes the source", () => {
    // GIVEN a started stream
    const { stream, instances } = startedStream();
    instances[0]!.emit(makeState());

    // WHEN it stops, and a minute passes
    stream.stop();
    vi.advanceTimersByTime(60_000);

    // THEN the source is closed and no other was opened
    expect(instances[0]!.readyState).toBe(FakeEventSource.CLOSED);
    expect(instances).toHaveLength(1);
  });

  it("a message that arrives late on a stopped stream changes nothing", () => {
    // GIVEN a stream that heard a state, then stopped
    const { stream, queryClient, instances } = startedStream();
    const before = makeState({ mode: "sieste", service: "sieste" });
    instances[0]!.emit(before);
    const snapshot = stream.snapshot();
    stream.stop();

    // WHEN its source still delivers a message it had queued
    vi.advanceTimersByTime(2_000);
    instances[0]!.deliverLate(makeState({ mode: "maintenance" }));

    // THEN the cache and the snapshot are as they were
    expect(queryClient.getQueryData(getStateQueryKey())).toEqual(before);
    expect(queryClient.getQueryState(getStateQueryKey())?.dataUpdatedAt).toBe(START.getTime());
    expect(stream.snapshot()).toBe(snapshot);
  });

  it("opens a single source however many times it is started", () => {
    // GIVEN a started stream
    const { stream, instances } = startedStream();

    // WHEN it is started again
    stream.start();

    // THEN there is still one source
    expect(instances).toHaveLength(1);
  });

  it("ignores a message that is not JSON, and it is no sign of life", () => {
    // GIVEN a live stream, and a console that is told of the message
    const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
    onTestFinished(() => warn.mockRestore());
    const { stream, queryClient, instances } = startedStream();
    instances[0]!.emit(makeState());
    const received = queryClient.getQueryData(getStateQueryKey());

    // WHEN, 15 s later, a message that is not JSON arrives (and one that is JSON but not an object)
    vi.advanceTimersByTime(15_000);
    instances[0]!.emit("not json {");
    instances[0]!.emit("null");

    // THEN nothing was written, and nothing thrown
    expect(queryClient.getQueryData(getStateQueryKey())).toBe(received);
    expect(stream.snapshot().lastMessageAt).toBe(START.getTime());
    expect(warn).toHaveBeenCalledTimes(2);

    // WHEN 5 more seconds pass
    vi.advanceTimersByTime(5_000);

    // THEN the stream counts 20 s since the last real message: it is silent
    expect(stream.snapshot().status).toBe("silent");
  });

  describe("when the page was frozen", () => {
    /** A stream on an injected clock that the test moves by hand: `tick` moves it and lets the timer fire. */
    function streamOnOwnClock(): {
      stream: StateStream;
      instances: FakeEventSource[];
      jump: (ms: number) => void;
      tick: (ms: number) => void;
    } {
      let current = START.getTime();
      const sources = fakeEventSources();
      const stream = new StateStream(new QueryClient(), { createEventSource: sources.create, now: () => current });
      stream.start();
      onTestFinished(() => stream.stop());
      return {
        stream,
        instances: sources.instances,
        // A jump of the clock with no timer firing: what a frozen page lives through.
        jump(ms) {
          current += ms;
        },
        // The time passes one second at a time, as the timer sees it: a tick finds the clock 1 s further than the last.
        tick(ms) {
          for (let elapsed = 0; elapsed < ms; elapsed += 1_000) {
            current += 1_000;
            vi.advanceTimersByTime(1_000);
          }
        },
      };
    }

    it("does not judge a silence after a long freeze: it waits for a message, then counts 20 s again", () => {
      // GIVEN a live stream
      const { stream, instances, jump, tick } = streamOnOwnClock();
      instances[0]!.emit(makeState());
      tick(1_000);
      expect(stream.snapshot().status).toBe("live");

      // WHEN the page is frozen for 8 h and the timer fires again
      jump(8 * 60 * 60 * 1_000);
      vi.advanceTimersByTime(1_000);

      // THEN it is not silent: it waits, on a new source, and keeps what it knew of the babyphone
      expect(stream.snapshot().status).toBe("connecting");
      expect(stream.snapshot().reachedSinceOpening).toBe(true);
      expect(instances).toHaveLength(2);
      expect(instances[0]!.readyState).toBe(FakeEventSource.CLOSED);

      // WHEN 19 s pass without a message
      tick(SSE_SILENCE_MS - 1_000);

      // THEN it still waits
      expect(stream.snapshot().status).toBe("connecting");
      expect(instances).toHaveLength(2);

      // WHEN the 20 s since the freeze are over
      tick(1_000);

      // THEN it is silent
      expect(stream.snapshot().status).toBe("silent");
      expect(instances).toHaveLength(3);
    });

    it("is live again at the message of the new source", () => {
      // GIVEN a stream that was frozen for 8 h
      const { stream, instances, jump } = streamOnOwnClock();
      instances[0]!.emit(makeState());
      jump(8 * 60 * 60 * 1_000);
      vi.advanceTimersByTime(1_000);

      // WHEN the new source sends the state it gives at the connection
      instances[1]!.emit(makeState());

      // THEN it is live
      expect(stream.snapshot().status).toBe("live");
    });

    it("a restart of the silence clock after a freeze is not repeated by the next timer tick", () => {
      // GIVEN a live stream that was frozen for 8 h
      const { stream, instances, jump, tick } = streamOnOwnClock();
      instances[0]!.emit(makeState());
      jump(8 * 60 * 60 * 1_000);

      // WHEN the app, back at the front, restarts the silence clock, and the new source sends its state
      stream.restartSilenceClock();
      instances[1]!.emit(makeState());

      // THEN the stream is live on two sources
      expect(stream.snapshot().status).toBe("live");
      expect(instances).toHaveLength(2);

      // WHEN the timer fires for the first time since the freeze
      tick(1_000);

      // THEN it does not see the freeze again: still live, no third source
      expect(stream.snapshot().status).toBe("live");
      expect(instances).toHaveLength(2);
    });

    it("does the same when the clock of the phone was set back", () => {
      // GIVEN a live stream
      const { stream, instances, jump, tick } = streamOnOwnClock();
      instances[0]!.emit(makeState());

      // WHEN the clock is set back by an hour, and the timer fires
      jump(-60 * 60 * 1_000);
      vi.advanceTimersByTime(1_000);

      // THEN the time it counted is not to be trusted: it waits on a new source
      expect(stream.snapshot().status).toBe("connecting");
      expect(instances).toHaveLength(2);

      // WHEN 20 s pass without a message
      tick(SSE_SILENCE_MS);

      // THEN it tells the silence, instead of waiting for the old time to come back
      expect(stream.snapshot().status).toBe("silent");
    });

    it("a pause shorter than the gap is not a freeze", () => {
      // GIVEN a live stream
      const { stream, instances, jump } = streamOnOwnClock();
      instances[0]!.emit(makeState());

      // WHEN the timer is late by just under the gap
      jump(SUSPENDED_GAP_MS - 1_000);
      vi.advanceTimersByTime(1_000);

      // THEN it stays live on its source
      expect(stream.snapshot().status).toBe("live");
      expect(instances).toHaveLength(1);
    });
  });

  it("tells its listeners when its snapshot changes, and only then", () => {
    // GIVEN a listener
    const { stream, instances } = startedStream();
    const listener = vi.fn();
    const unsubscribe = stream.subscribe(listener);

    // WHEN nothing happens
    vi.advanceTimersByTime(5_000);

    // THEN it was not told, and the snapshot is the same object (what `useSyncExternalStore` needs)
    expect(listener).not.toHaveBeenCalled();
    expect(stream.snapshot()).toBe(stream.snapshot());

    // WHEN a message arrives
    instances[0]!.emit(makeState());

    // THEN it was told once
    expect(listener).toHaveBeenCalledTimes(1);

    // WHEN it unsubscribes and another message arrives
    unsubscribe();
    vi.advanceTimersByTime(1_000);
    instances[0]!.emit(makeState());

    // THEN it hears nothing more
    expect(listener).toHaveBeenCalledTimes(1);
  });
});

describe("what the stream says of the state that the screens show", () => {
  const CASES: [string, StreamSnapshot, { old: boolean; reconnecting: boolean }][] = [
    ["live", { status: "live", lastMessageAt: 1_000, reachedSinceOpening: true }, { old: false, reconnecting: false }],
    [
      "connecting at the launch",
      { status: "connecting", lastMessageAt: null, reachedSinceOpening: false },
      { old: false, reconnecting: false },
    ],
    [
      "connecting after a restart of the clock",
      { status: "connecting", lastMessageAt: 1_000, reachedSinceOpening: true },
      { old: true, reconnecting: true },
    ],
    [
      "silent",
      { status: "silent", lastMessageAt: 1_000, reachedSinceOpening: true },
      { old: true, reconnecting: false },
    ],
    [
      "silent, never heard",
      { status: "silent", lastMessageAt: null, reachedSinceOpening: false },
      { old: true, reconnecting: false },
    ],
  ];

  it.each(CASES)("tells an old state and a reconnection: %s", (_case, snapshot, expected) => {
    // GIVEN a snapshot of the stream
    // WHEN the screens ask
    // THEN the state is old when the babyphone is silent or the stream waits again for a message it had before, and the
    // app says that it reconnects only in the second case
    expect({ old: isOldState(snapshot), reconnecting: isReconnecting(snapshot) }).toEqual(expected);
  });
});

/** A started stream that reads the pairing as the app does, from a babyphone whose `GET /api/state` answers `status`. */
async function closedSource(answer: () => Response) {
  vi.useFakeTimers();
  onTestFinished(() => {
    vi.useRealTimers();
  });
  const sources = fakeEventSources();
  const onUnpaired = vi.fn(() => stream.stop());
  onTestFinished(onNotPaired(onUnpaired));
  // eslint-disable-next-line react-hooks/rules-of-hooks -- test helper, not a hook
  useFakeApi({ "GET /api/state": answer });
  const stream: StateStream = new StateStream(new QueryClient(), {
    createEventSource: sources.create,
    checkPairing: async () => {
      await getState({ throwOnError: true });
    },
  });
  onTestFinished(() => stream.stop());
  stream.start();
  sources.instances[0]!.fail();
  await vi.advanceTimersByTimeAsync(CLOSED_RETRY_MS);
  return { instances: sources.instances, onUnpaired };
}

describe("StateStream and the pairing", () => {
  it("a stream closed by a 401 is not reopened", async () => {
    // GIVEN a source closed for good, and a babyphone that no longer knows this device
    const { instances, onUnpaired } = await closedSource(() =>
      Response.json({ detail: "x", code: "not_paired" }, { status: 401 }),
    );

    // THEN the read said so, and no source follows
    expect(onUnpaired).toHaveBeenCalledTimes(1);
    await vi.advanceTimersByTimeAsync(SSE_SILENCE_MS * 3);
    expect(instances).toHaveLength(1);
  });

  it("a stream closed by a 502 is reopened", async () => {
    // GIVEN a source closed for good, and nginx in front of a web service that is stopped
    const { instances, onUnpaired } = await closedSource(() => new Response("<html></html>", { status: 502 }));

    // THEN a new source is open
    expect(onUnpaired).not.toHaveBeenCalled();
    expect(instances).toHaveLength(2);
  });

  it("reads the nest again when the devices of the state change", () => {
    // GIVEN a stream, and a nest that was read
    const { queryClient, instances } = startedStream();
    queryClient.setQueryData(getNestQueryKey(), {} as never);
    const stale = () => queryClient.getQueryState(getNestQueryKey())?.isInvalidated;
    instances[0]!.emit(makeState({ recipients: [makePhone({ id: 1 })] }));

    // WHEN the same devices come again
    instances[0]!.emit(makeState({ recipients: [makePhone({ id: 1, name: "Parent A" })] }));
    // THEN the nest is still good
    expect(stale()).toBe(false);

    // WHEN a device joins
    instances[0]!.emit(makeState({ recipients: [makePhone({ id: 1 }), makePhone({ id: 2 })] }));
    // THEN the nest is read again
    expect(stale()).toBe(true);
  });
});
