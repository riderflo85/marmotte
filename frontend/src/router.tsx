import type { QueryClient } from "@tanstack/react-query";
import { createRouter, type RouterHistory } from "@tanstack/react-router";

import { routeTree } from "./routeTree.gen.ts";

/**
 * What every route can read from its context: the cache of the answers, for the loaders and `beforeLoad` hooks.
 *
 * https://tanstack.com/router/latest/docs/framework/react/guide/router-context
 */
export type RouterContext = { queryClient: QueryClient };

/**
 * Builds the router of the app: the generated route tree, and the cache of the answers in its context.
 * `history` is the browser's by default; the tests give an in-memory one.
 *
 * https://tanstack.com/router/latest/docs/framework/react/api/router/createRouterFunction
 * https://tanstack.com/router/latest/docs/framework/react/guide/history-types#memory-routing
 */
export function createAppRouter(queryClient: QueryClient, history?: RouterHistory) {
  return createRouter({ routeTree, history, context: { queryClient } });
}

// Tells TanStack Router which router the app has, so that `Link`, `useSearch`… check paths and parameters.
// https://tanstack.com/router/latest/docs/framework/react/api/router/RegisterType
// https://tanstack.com/router/latest/docs/framework/react/guide/type-safety
declare module "@tanstack/react-router" {
  interface Register {
    router: ReturnType<typeof createAppRouter>;
  }
}
