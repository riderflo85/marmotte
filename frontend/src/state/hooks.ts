import { useQuery } from "@tanstack/react-query";
import { useCallback, useEffect, useState, useSyncExternalStore } from "react";

import type { StateOut } from "../api/generated";
import { getStateOptions } from "../api/generated/@tanstack/react-query.gen";
import { pairing, stateStream } from "../services.ts";
import type { PairingStatus } from "./pairing.ts";
import type { StateStream, StreamSnapshot } from "./stateStream.ts";

/**
 * The state of the babyphone, and the time it was received (for the countdowns).
 *
 * The state is the one the stream wrote into the cache. `getStateOptions()` reads it once (`GET /api/state`) when the
 * cache is empty, at the opening, before the first message of the stream. `staleTime: Infinity`: the cache is never
 * out of date by itself, so nothing is read again on focus or on mount, the stream alone changes it. `retry: false`: a
 * failed first read is shown at once (`isError`), the stream may well bring the state a moment later.
 *
 * `receivedAt` is `dataUpdatedAt`, the time the stream stamped (`updatedAt` of `setQueryData`), or the time of the
 * first read; `0` while there is no state.
 *
 * https://tanstack.com/query/latest/docs/framework/react/reference/useQuery
 * https://tanstack.com/query/latest/docs/framework/react/guides/important-defaults
 */
export function useBabyphoneState(): { state: StateOut | undefined; receivedAt: number; isError: boolean } {
  const { data, dataUpdatedAt, isError } = useQuery({ ...getStateOptions(), staleTime: Infinity, retry: false });
  return { state: data, receivedAt: dataUpdatedAt, isError };
}

/**
 * The time now (ms), read again every `intervalMs`: a component that counts down uses it to draw again. `clock` is the
 * time of the device by default; another one must keep its identity.
 *
 * https://developer.mozilla.org/en-US/docs/Web/API/Window/setInterval
 */
export function useNow(intervalMs = 1000, clock: () => number = Date.now): number {
  const [now, setNow] = useState(clock);
  useEffect(() => {
    const timer = setInterval(() => setNow(clock()), intervalMs);
    return () => clearInterval(timer);
  }, [intervalMs, clock]);
  return now;
}

/**
 * What the app knows of its connection to the babyphone (`StateStream.snapshot`). `stream` is the one of the app; a test
 * gives its own.
 *
 * https://react.dev/reference/react/useSyncExternalStore
 */
export function useStreamSnapshot(stream: StateStream = stateStream): StreamSnapshot {
  // `subscribe` is a method that needs its object: a function of its own, stable while the stream is the same.
  const subscribe = useCallback((listener: () => void) => stream.subscribe(listener), [stream]);
  return useSyncExternalStore(subscribe, () => stream.snapshot());
}

/**
 * What the app knows of the pairing of this device (`PairingStore.snapshot`).
 *
 * https://react.dev/reference/react/useSyncExternalStore
 */
export function usePairing(): PairingStatus {
  return useSyncExternalStore(subscribeToPairing, () => pairing.snapshot());
}

function subscribeToPairing(listener: () => void): () => void {
  return pairing.subscribe(listener);
}
