import { onTestFinished } from "vitest";

import { configureApiClient } from "../api/client.ts";
import { client } from "../api/generated/client.gen";

/** An address for the requests of the tests: a `Request` refuses a relative address outside a browser. */
const TEST_BASE_URL = "http://marmotte.test";

/**
 * What a fake API answers for one request: a status (200 by default) and a JSON body (none by default),
 * or a function that builds the whole response from the request.
 */
export type FakeRoute = { status?: number; body?: unknown } | ((request: Request) => Response | Promise<Response>);

/**
 * Gives a `fetch` that answers from `routes` instead of the network. A key is the method and the path:
 * `"POST /api/modes/sieste"` (the query string does not count).
 *
 * A request with no route fails: the `fetch` rejects, and `onMissing` (if given) hears of it first.
 */
export function fakeApi(routes: Record<string, FakeRoute>, onMissing?: (key: string) => void): typeof fetch {
  return async (input, init) => {
    const request = new Request(input, init);
    const key = `${request.method} ${new URL(request.url).pathname}`;
    const route: FakeRoute | undefined = routes[key];
    if (route === undefined) {
      onMissing?.(key);
      throw new Error(`fakeApi: no route for ${key}`);
    }
    if (typeof route === "function") {
      return route(request);
    }
    const status = route.status ?? 200;
    return route.body === undefined ? new Response(null, { status }) : Response.json(route.body, { status });
  };
}

/**
 * Sends the requests of the generated client to `routes` for the rest of the current test; call it inside the test
 * (or a `beforeEach`), before the app renders.
 *
 * The client is set up as in the app (`configureApiClient`: a refusal body becomes an `ApiRefusal`), with an absolute
 * address and the fake `fetch`. At the end of the test its previous configuration comes back, and the test fails if a
 * request had no route (the app may well have hidden that failure behind its own error message).
 */
export function useFakeApi(routes: Record<string, FakeRoute>): void {
  const { baseUrl, fetch: previousFetch } = client.getConfig();
  const missing: string[] = [];
  configureApiClient();
  client.setConfig({ baseUrl: TEST_BASE_URL, fetch: fakeApi(routes, (key) => missing.push(key)) });
  onTestFinished(() => {
    client.setConfig({ baseUrl, fetch: previousFetch });
    if (missing.length > 0) {
      throw new Error(`useFakeApi: requests with no route: ${missing.join(", ")}`);
    }
  });
}
