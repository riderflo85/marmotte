import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { getStateQueryKey } from "../api/generated/@tanstack/react-query.gen";
import { stubDocumentVisibility } from "../test/fakePage.ts";
import { type FakeLive, stubLive } from "../test/fakeLive.ts";
import { makeState } from "../test/stateFixture.ts";
import { NO_VIDEO_RETRY_DELAY_MS } from "./session.ts";
import { useLiveSession } from "./useLiveSession.ts";

/** What a test of the hook has: a cache the test writes the state into, the fake live, and the hook rendered. */
function setup(
  initialState = makeState({ mode: "sieste", service: "sieste" }),
  options: { strictMode?: boolean; active?: boolean } = {},
) {
  // The fake live comes first: it sets the address of the client, which is part of the key of the state in the cache.
  const live = stubLive();
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  queryClient.setQueryData(getStateQueryKey(), initialState);
  function Wrapper({ children }: { children: ReactNode }) {
    return <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>;
  }
  const rendered = renderHook(({ active }) => useLiveSession(active), {
    initialProps: { active: options.active ?? false },
    wrapper: Wrapper,
    reactStrictMode: options.strictMode,
  });
  return { queryClient, live, ...rendered };
}

/** Lets `ms` of the fake clock go by, and what waits only for promises with it. */
async function wait(ms: number): Promise<void> {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
}

/** The camera is down and the relay says so: two answers without video, up to the sound flowing alone. */
async function audioOnly(live: FakeLive): Promise<void> {
  live.answer.video = false;
  await wait(NO_VIDEO_RETRY_DELAY_MS);
  live.connections.at(-1)!.setConnectionState("connected");
  live.connections.at(-1)!.stats = [{ type: "inbound-rtp", kind: "audio", bytesReceived: 100 }];
  await wait(1_000);
}

/** The babyphone says the camera works again. */
async function cameraComesBack(queryClient: QueryClient): Promise<void> {
  await act(async () => {
    queryClient.setQueryData(getStateQueryKey(), makeState({ mode: "sieste", service: "sieste" }));
    await vi.advanceTimersByTimeAsync(0);
  });
}

/** The live asked to look for the image again gets no video from the relay twice, and plays the sound alone. */
async function soundAloneAgain(live: FakeLive): Promise<void> {
  await wait(NO_VIDEO_RETRY_DELAY_MS);
  live.connections.at(-1)!.setConnectionState("connected");
  live.connections.at(-1)!.stats = [{ type: "inbound-rtp", kind: "audio", bytesReceived: 100 }];
  await wait(1_000);
}

/** The sound flows on the current connection for `seconds` (a counter that stops would be a frozen live). */
async function flowSound(live: FakeLive, seconds: number): Promise<void> {
  const connection = live.connections.at(-1)!;
  for (let second = 1; second <= seconds; second += 1) {
    connection.stats = [{ type: "inbound-rtp", kind: "audio", bytesReceived: 100 + 100 * second }];
    await wait(1_000);
  }
}

describe("useLiveSession", () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("opens no connection while it is not active", () => {
    // GIVEN / WHEN a screen that does not show the live
    const { live, result } = setup();

    // THEN the session is idle and nothing was opened
    expect(result.current.snapshot().status).toBe("idle");
    expect(live.connections).toHaveLength(0);
  });

  it("opens the live when it becomes active and closes it when it no longer is", () => {
    // GIVEN a screen that does not show the live
    const { live, rerender, result } = setup();

    // WHEN it shows the live
    rerender({ active: true });

    // THEN a connection is made and the session is connecting, with a stream for the video element
    expect(live.connections).toHaveLength(1);
    expect(result.current.snapshot().status).toBe("connecting");
    expect(result.current.snapshot().stream).not.toBeNull();

    // WHEN it stops showing the live
    rerender({ active: false });

    // THEN the connection is closed and the session is closed
    expect(live.connections[0]!.closed).toBe(true);
    expect(result.current.snapshot().status).toBe("closed");
  });

  it("closes the live when the screen goes away", () => {
    // GIVEN a live that is open
    const { live, queryClient, rerender, unmount } = setup();
    rerender({ active: true });
    expect(live.connections).toHaveLength(1);

    // WHEN the screen goes away
    unmount();

    // THEN the connection is closed, and the session left no wait (the timers of the cache of the answers are not its)
    expect(live.connections[0]!.closed).toBe(true);
    queryClient.clear();
    expect(vi.getTimerCount()).toBe(0);
  });

  it("in strict mode, which mounts, unmounts and mounts again, sends a single offer to the babyphone", async () => {
    // GIVEN the app as `main.tsx` renders it in development (`<StrictMode>`), on a screen that shows the live at once
    // https://react.dev/reference/react/StrictMode#fixing-bugs-found-by-re-running-effects-an-extra-time
    const { live, result } = setup(undefined, { strictMode: true, active: true });

    // WHEN the effects have run twice (open, close, open) and what waits only for promises has had its turn
    await wait(0);

    // THEN the first connection was closed before it asked anything, the second one is open, and the babyphone got one
    // offer, the one of the connection that stayed: never the same offer twice
    expect(live.connections).toHaveLength(2);
    expect(live.connections[0]!.closed).toBe(true);
    expect(live.connections[1]!.closed).toBe(false);
    expect(live.offers).toEqual([live.connections[1]!.offerSdp]);
    expect(result.current.snapshot().status).toBe("connecting");
  });

  it("closes the live when the app is hidden and opens a new one when it comes back", () => {
    // GIVEN a live that is open on a page in front
    const page = stubDocumentVisibility();
    const { live, rerender, result } = setup();
    rerender({ active: true });
    expect(live.connections).toHaveLength(1);

    // WHEN the app goes to the background
    act(() => {
      page.hide();
    });

    // THEN the live is closed
    expect(live.connections[0]!.closed).toBe(true);
    expect(result.current.snapshot().status).toBe("closed");

    // WHEN the app comes back to the front
    act(() => {
      page.show();
    });

    // THEN a new connection is made, and the old one is not the one in use
    expect(live.connections).toHaveLength(2);
    expect(live.connections[1]!.closed).toBe(false);
    expect(result.current.snapshot().status).toBe("connecting");
  });

  it("opens nothing for a screen that becomes active while the app is hidden", () => {
    // GIVEN an app in the background
    const page = stubDocumentVisibility();
    const { live, rerender } = setup();
    act(() => {
      page.hide();
    });

    // WHEN a screen asks for the live
    rerender({ active: true });

    // THEN nothing is opened until the app comes back
    expect(live.connections).toHaveLength(0);
    act(() => {
      page.show();
    });
    expect(live.connections).toHaveLength(1);
  });

  describe("when the sound comes alone", () => {
    it("asks for the image again when the camera is ok while the sound is alone", async () => {
      // GIVEN a camera that was down: the live plays the sound alone
      const { live, queryClient, rerender, result } = setup(
        makeState({ mode: "sieste", service: "sieste", camera: { status: "failed" } }),
      );
      rerender({ active: true });
      await audioOnly(live);
      expect(result.current.snapshot().status).toBe("audio-only");
      const connections = live.connections.length;

      // WHEN the babyphone says the camera works again, and the relay now sends the video
      live.answer.video = true;
      await act(async () => {
        queryClient.setQueryData(getStateQueryKey(), makeState({ mode: "sieste", service: "sieste" }));
        await vi.advanceTimersByTimeAsync(0);
      });

      // THEN the live is opened again to find the image: a new connection, with a new offer
      expect(live.connections).toHaveLength(connections + 1);
      expect(result.current.snapshot().status).toBe("connecting");
      expect(new Set(live.offers).size).toBe(live.offers.length);
    });

    it("asks for the image again when the camera came back before the sound alone was reached", async () => {
      // GIVEN a camera that was down, and a live that is still connecting (its second try is under way)
      const { live, queryClient, rerender, result } = setup(
        makeState({ mode: "sieste", service: "sieste", camera: { status: "failed" } }),
      );
      rerender({ active: true });
      live.answer.video = false;
      await wait(0);
      expect(result.current.snapshot().status).toBe("connecting");

      // WHEN the camera comes back while the live is not sound only yet: nothing to do for the live
      act(() => {
        queryClient.setQueryData(getStateQueryKey(), makeState({ mode: "sieste", service: "sieste" }));
      });
      expect(live.connections).toHaveLength(1);

      // AND the relay, which has not seen the camera come back yet, gives the sound alone
      await wait(NO_VIDEO_RETRY_DELAY_MS);
      live.connections.at(-1)!.setConnectionState("connected");
      live.connections.at(-1)!.stats = [{ type: "inbound-rtp", kind: "audio", bytesReceived: 100 }];
      const connections = live.connections.length;
      live.answer.video = true;
      await wait(1_000);

      // THEN, as soon as the live is sound only while the camera is ok, the image is asked for again
      expect(live.connections.length).toBeGreaterThan(connections);
    });

    it("asks only once per episode of a camera that is ok", async () => {
      // GIVEN a live that is sound only, and a camera that comes back: the live asked once, and the relay still sends
      // no video (the state says ok, the relay does not agree yet)
      const { live, queryClient, rerender, result } = setup(
        makeState({ mode: "sieste", service: "sieste", camera: { status: "failed" } }),
      );
      rerender({ active: true });
      await audioOnly(live);
      await cameraComesBack(queryClient);
      expect(live.connections).toHaveLength(3);
      await soundAloneAgain(live);
      expect(result.current.snapshot().status).toBe("audio-only");
      const connections = live.connections.length;
      const offers = live.offers.length;

      // WHEN a minute goes by with the sound flowing, and another state of an ok camera arrives
      await act(async () => {
        queryClient.setQueryData(
          getStateQueryKey(),
          makeState({ mode: "countdown", service: "sieste", countdown_remaining_s: 5 }),
        );
        await vi.advanceTimersByTimeAsync(0);
      });
      await flowSound(live, 60);

      // THEN the live stays sound only: no new try, no new offer
      expect(live.connections).toHaveLength(connections);
      expect(live.offers).toHaveLength(offers);
      expect(result.current.snapshot().status).toBe("audio-only");
    });

    it("asks once more when the camera leaves ok and comes back", async () => {
      // GIVEN a live that is sound only after it asked once, in an episode of a camera that is ok
      const { live, queryClient, rerender, result } = setup(
        makeState({ mode: "sieste", service: "sieste", camera: { status: "failed" } }),
      );
      rerender({ active: true });
      await audioOnly(live);
      await cameraComesBack(queryClient);
      await soundAloneAgain(live);
      expect(result.current.snapshot().status).toBe("audio-only");
      const connections = live.connections.length;

      // WHEN the camera fails, then works again
      await act(async () => {
        queryClient.setQueryData(
          getStateQueryKey(),
          makeState({ mode: "sieste", service: "sieste", camera: { status: "failed" } }),
        );
        await vi.advanceTimersByTimeAsync(0);
      });
      expect(live.connections).toHaveLength(connections);
      await cameraComesBack(queryClient);

      // THEN the live asks for the image once more: a new try
      expect(live.connections).toHaveLength(connections + 1);
      expect(result.current.snapshot().status).toBe("connecting");
    });

    it("does not ask again while the camera is down", async () => {
      // GIVEN a live that is sound only, on a camera that is down
      const { live, queryClient, rerender, result } = setup(
        makeState({ mode: "sieste", service: "sieste", camera: { status: "failed" } }),
      );
      rerender({ active: true });
      await audioOnly(live);
      expect(result.current.snapshot().status).toBe("audio-only");
      const connections = live.connections.length;

      // WHEN another state arrives, the camera still down
      await act(async () => {
        queryClient.setQueryData(
          getStateQueryKey(),
          makeState({ mode: "sieste", service: "sieste", camera: { status: "failed", failure_accepted: true } }),
        );
        await vi.advanceTimersByTimeAsync(0);
      });

      // THEN the live is left as it is
      expect(live.connections).toHaveLength(connections);
      expect(result.current.snapshot().status).toBe("audio-only");
    });

    it("does not reopen a live that plays the image", async () => {
      // GIVEN a live that plays the image, on a camera that is ok
      const { live, queryClient, rerender, result } = setup();
      rerender({ active: true });
      await wait(0);
      live.connections[0]!.setConnectionState("connected");
      live.connections[0]!.stats = [{ type: "inbound-rtp", kind: "video", framesDecoded: 10 }];
      await wait(1_000);
      expect(result.current.snapshot().status).toBe("playing");

      // WHEN another state arrives
      await act(async () => {
        queryClient.setQueryData(getStateQueryKey(), makeState({ mode: "sieste", service: "sieste" }));
        await vi.advanceTimersByTimeAsync(0);
      });

      // THEN the live stays the same: one connection
      expect(live.connections).toHaveLength(1);
      expect(result.current.snapshot().status).toBe("playing");
    });
  });
});
