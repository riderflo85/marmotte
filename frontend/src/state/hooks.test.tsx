import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { describe, expect, it, onTestFinished, vi } from "vitest";

import { getStateQueryKey } from "../api/generated/@tanstack/react-query.gen";
import { fakeEventSources } from "../test/fakeEventSource.ts";
import { useFakeApi } from "../test/fakeApi.ts";
import { makeState } from "../test/stateFixture.ts";
import { useBabyphoneState, useNow, useStreamSnapshot } from "./hooks.ts";
import { StateStream } from "./stateStream.ts";

function wrapperFor(queryClient: QueryClient): (props: { children: ReactNode }) => ReactNode {
  return function Wrapper({ children }) {
    return <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>;
  };
}

describe("useBabyphoneState", () => {
  it("gives the state of the cache and the time it was received", () => {
    // GIVEN a state that the stream wrote into the cache at a known time
    const queryClient = new QueryClient();
    const state = makeState({ mode: "sieste", service: "sieste" });
    queryClient.setQueryData(getStateQueryKey(), state, { updatedAt: 1_234_000 });

    // WHEN a component reads it
    const { result } = renderHook(() => useBabyphoneState(), { wrapper: wrapperFor(queryClient) });

    // THEN it has the state and its time, and nothing is read from the babyphone: the cache never goes out of date
    expect(result.current).toEqual({ state, receivedAt: 1_234_000, isError: false });
    expect(queryClient.isFetching()).toBe(0);
  });

  it("reads the state once when the cache is empty, and says when it cannot", async () => {
    // GIVEN a babyphone that cannot give its state
    useFakeApi({ "GET /api/state": { status: 500 } });
    const queryClient = new QueryClient();

    // WHEN a component reads the state of an empty cache
    const { result } = renderHook(() => useBabyphoneState(), { wrapper: wrapperFor(queryClient) });

    // THEN there is nothing to show, then the failure is reported, with no new attempt
    expect(result.current.state).toBeUndefined();
    await waitFor(() => expect(result.current.isError).toBe(true));
    expect(result.current.state).toBeUndefined();
  });
});

describe("useNow", () => {
  it("gives the time again at each interval", () => {
    // GIVEN a component that reads the time every second, on a fake clock
    vi.useFakeTimers();
    onTestFinished(() => {
      vi.useRealTimers();
    });
    vi.setSystemTime(new Date("2026-12-09T10:00:00Z"));
    const { result } = renderHook(() => useNow(1_000));
    const first = result.current;
    expect(first).toBe(Date.now());

    // WHEN 3 s pass
    act(() => {
      vi.advanceTimersByTime(3_000);
    });

    // THEN it reads the new time
    expect(result.current).toBe(first + 3_000);
  });

  it("stops its timer when the component goes away", () => {
    // GIVEN a component that reads the time, on a fake clock
    vi.useFakeTimers();
    onTestFinished(() => {
      vi.useRealTimers();
    });
    const { unmount } = renderHook(() => useNow());
    expect(vi.getTimerCount()).toBe(1);

    // WHEN it goes away
    unmount();

    // THEN no timer is left
    expect(vi.getTimerCount()).toBe(0);
  });
});

describe("useStreamSnapshot", () => {
  it("follows the stream", () => {
    // GIVEN a started stream on a fake source, read by a component
    const sources = fakeEventSources();
    const stream = new StateStream(new QueryClient(), { createEventSource: sources.create });
    stream.start();
    onTestFinished(() => stream.stop());
    const { result } = renderHook(() => useStreamSnapshot(stream));
    expect(result.current.status).toBe("connecting");

    // WHEN a message arrives
    act(() => {
      sources.instances[0]!.emit(makeState());
    });

    // THEN the component sees it live
    expect(result.current.status).toBe("live");
    expect(result.current.reachedSinceOpening).toBe(true);
  });
});
