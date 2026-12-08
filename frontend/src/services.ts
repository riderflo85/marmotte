import { QueryClient } from "@tanstack/react-query";

/**
 * The cache of the answers of the babyphone, shared by the whole app.
 *
 * One retry: a request that fails once gets a second chance, then the screen shows the failure.
 *
 * https://tanstack.com/query/latest/docs/framework/react/reference/QueryClient
 * https://tanstack.com/query/latest/docs/framework/react/guides/query-retries
 */
export const queryClient = new QueryClient({ defaultOptions: { queries: { retry: 1 } } });
