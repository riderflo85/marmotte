import { onTestFinished, vi } from "vitest";

import { fakeApi, type FakeRoute, useFakeApi } from "./fakeApi.ts";

/**
 * `useFakeApi` for the screens of the pairing: the three ways into the nest are sent with a `fetch` of their own (a
 * longer delay), built on the one of the page, so that one is faked too.
 */
export function fakePairingApi(routes: Record<string, FakeRoute>): void {
  // eslint-disable-next-line react-hooks/rules-of-hooks -- test helper, not a hook
  useFakeApi(routes);
  vi.stubGlobal("fetch", fakeApi(routes));
  onTestFinished(() => {
    vi.unstubAllGlobals();
  });
}
