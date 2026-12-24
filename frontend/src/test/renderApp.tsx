import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createMemoryHistory, RouterProvider } from "@tanstack/react-router";
import { render } from "@testing-library/react";
import { onTestFinished } from "vitest";

import { createAppRouter } from "../router.tsx";
import { pairing, provideOpening } from "../services.ts";
import { OpeningController } from "../state/opening.ts";

/**
 * Renders the whole app (shell and routes) on `path`, with a history in memory: no browser address is touched.
 *
 * It waits for the first load of the router, so the screen of the route is there when it returns (the component of
 * a route is a separate chunk to load). Gives the router and the cache of the answers for the test to read, and the
 * opening of the app (built as `main.tsx` builds it, with no new version waiting and no subscription to send), which
 * the end of the first launch calls.
 *
 * https://tanstack.com/router/latest/docs/framework/react/guide/history-types#memory-routing
 */
export async function renderApp(
  path: string,
  options: { queryClient?: QueryClient } = {},
): Promise<{ router: ReturnType<typeof createAppRouter>; queryClient: QueryClient; opening: OpeningController }> {
  // No retry by default: a failed request must fail the test at once, not after a delay.
  // https://tanstack.com/query/latest/docs/framework/react/guides/testing
  const queryClient = options.queryClient ?? new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const router = createAppRouter(queryClient, createMemoryHistory({ initialEntries: [path] }));
  await router.load();
  const opening = new OpeningController({
    router,
    queryClient,
    appUpdate: { isWaiting: () => false, apply: () => Promise.resolve() },
    resend: () => Promise.resolve(),
    pairing,
    storage: window.localStorage,
  });
  provideOpening(opening);
  onTestFinished(() => provideOpening(null));
  render(
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return { router, queryClient, opening };
}
