import { QueryClient } from "@tanstack/react-query";
import { vi } from "vitest";

import type { StateOut } from "../api/generated";
import { getStateQueryKey } from "../api/generated/@tanstack/react-query.gen";
import { WIDE_QUERY } from "../components/useMediaQuery.ts";
import { setWelcomeDone } from "../device/identity.ts";
import type { FakeRoute } from "./fakeApi.ts";
import { stubLive } from "./fakeLive.ts";
import { stubMatchMedia } from "./fakeMatchMedia.ts";
import { renderApp } from "./renderApp.tsx";
import { makeNetworks } from "./stateFixture.ts";

/** What `renderAppWithState` lets a test choose. */
export type RenderAppWithStateOptions = {
  /** The address the app opens on (`/` by default). */
  path?: string;
  /** A tablet or a PC (`true`) rather than a phone (the default). */
  wide?: boolean;
  /** Whether the first launch is over on this device (`true` by default). */
  welcomeDone?: boolean;
  /** What the babyphone answers, by `"METHOD /api/path"`, besides the live. */
  routes?: Record<string, FakeRoute>;
};

/**
 * Renders the whole app on `options.path`, with `state` in the cache of the answers as the stream would have written it
 * (`null` leaves the cache empty, as before the first message), for the tests of the screens that read the state.
 *
 * The live connects to nothing (`live` lists its connections) and `play()` of the video does nothing (jsdom plays no
 * video). The first launch is over, so the app does not go to the welcome. `requests` lists, in order, the keys
 * (`"POST /api/modes/end"`) of the requests that reached one of `options.routes`.
 */
export async function renderAppWithState(state: StateOut | null, options: RenderAppWithStateOptions = {}) {
  vi.spyOn(HTMLMediaElement.prototype, "play").mockResolvedValue();
  stubMatchMedia({ [WIDE_QUERY]: options.wide ?? false });
  if (options.welcomeDone !== false) {
    setWelcomeDone(localStorage);
  }
  const requests: string[] = [];
  // The settings read the networks too: none is saved, unless the test says otherwise.
  const routes: Record<string, FakeRoute> = { "GET /api/networks": { body: makeNetworks() } };
  for (const [key, route] of Object.entries(options.routes ?? {})) {
    routes[key] = async (request) => {
      requests.push(key);
      if (typeof route === "function") {
        return route(request);
      }
      return route.body === undefined
        ? new Response(null, { status: route.status ?? 200 })
        : Response.json(route.body, { status: route.status ?? 200 });
    };
  }
  // The fake live comes first: it sets the address of the client, which is part of the key of the state in the cache.
  const live = stubLive(routes);
  // No retry: a failed request must fail the test at once, not after a delay.
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  if (state !== null) {
    queryClient.setQueryData(getStateQueryKey(), state);
  }
  const { router, opening } = await renderApp(options.path ?? "/", { queryClient });
  return { router, queryClient, opening, live, requests };
}
