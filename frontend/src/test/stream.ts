import { type QueryClient } from "@tanstack/react-query";
import { act } from "@testing-library/react";
import { vi } from "vitest";

import type { StateOut } from "../api/generated";
import { getStateQueryKey } from "../api/generated/@tanstack/react-query.gen";
import { stateStream } from "../services.ts";
import type { StreamSnapshot } from "../state/stateStream.ts";

/**
 * The stream brings a new state, as `StateStream` writes it into the cache, stamped with the time it was received
 * (`receivedAt`, now by default). Query tells its observers on the next turn of the event loop, so the test lets one go
 * by: do not use it under fake timers.
 *
 * https://tanstack.com/query/latest/docs/reference/QueryClient#queryclientsetquerydata
 */
export async function streamBrings(queryClient: QueryClient, state: StateOut, receivedAt = Date.now()): Promise<void> {
  await act(async () => {
    queryClient.setQueryData(getStateQueryKey(), state, { updatedAt: receivedAt });
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
}

/** What the connection of the app to the babyphone is, for the screens that read it, for the rest of the test. */
export function streamIs(snapshot: StreamSnapshot): void {
  vi.spyOn(stateStream, "snapshot").mockReturnValue(snapshot);
}
