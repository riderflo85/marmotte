import { QueryClient } from "@tanstack/react-query";

import { StateStream } from "./state/stateStream.ts";

/**
 * The cache of the answers of the babyphone, shared by the whole app.
 *
 * One retry: a request that fails once gets a second chance, then the screen shows the failure.
 *
 * https://tanstack.com/query/latest/docs/framework/react/reference/QueryClient
 * https://tanstack.com/query/latest/docs/framework/react/guides/query-retries
 */
export const queryClient = new QueryClient({ defaultOptions: { queries: { retry: 1 } } });

/**
 * The follower of the state of the babyphone: it reads the stream of states and writes each one into `queryClient`.
 * Created here, started by `main.tsx` at launch: building it opens nothing.
 */
export const stateStream = new StateStream(queryClient);
