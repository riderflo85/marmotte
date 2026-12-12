import type { ErrorOut } from "./generated";
import type { Client } from "./generated/client";
import { client } from "./generated/client.gen";

/** How long an ordinary request to the babyphone may take before it counts as unanswered. */
export const REQUEST_TIMEOUT_MS = 8_000;

/** How long the live offer may take: go2rtc waits for the end of the candidates gathering before it answers. */
export const OFFER_TIMEOUT_MS = 25_000;

/** Whether an error is what the API answers when it refuses (409, 503) or cannot find something (404): `ErrorOut`. */
function isRefusalBody(body: unknown): body is ErrorOut {
  return (
    typeof body === "object" &&
    body !== null &&
    "detail" in body &&
    typeof body.detail === "string" &&
    "code" in body &&
    typeof body.code === "string"
  );
}

/** A request the babyphone answered with a refusal: the HTTP status, the code the app reads and the API's sentence. */
export class ApiRefusal extends Error {
  readonly status: number;
  readonly code: string;
  readonly detail: string;

  // No parameter properties: `erasableSyntaxOnly` refuses them.
  constructor(status: number, code: string, detail: string) {
    super(detail);
    this.name = "ApiRefusal";
    this.status = status;
    this.code = code;
    this.detail = detail;
  }
}

/**
 * Gives a signal that aborts with the reason of the first of `signals` to abort.
 *
 * `AbortSignal.any` is missing before iOS 17.4: without it, an `AbortController` follows each signal.
 */
function anySignal(signals: AbortSignal[]): AbortSignal {
  if (typeof AbortSignal.any === "function") {
    // https://developer.mozilla.org/en-US/docs/Web/API/AbortSignal/any_static
    return AbortSignal.any(signals);
  }
  const controller = new AbortController();
  for (const signal of signals) {
    if (signal.aborted) {
      controller.abort(signal.reason);
      break;
    }
    signal.addEventListener("abort", () => controller.abort(signal.reason), { once: true });
  }
  return controller.signal;
}

/**
 * Gives a `fetch` that aborts after `timeoutMs`, on top of the signal of the request itself (if it has one).
 *
 * The generated client calls `fetch` with a `Request`, which carries the signal: both places are read.
 */
export function fetchWithTimeout(timeoutMs: number, baseFetch: typeof fetch = fetch): typeof fetch {
  return (input, init) => {
    const ownSignal = init?.signal ?? (input instanceof Request ? input.signal : undefined);
    // https://developer.mozilla.org/en-US/docs/Web/API/AbortSignal/timeout_static
    const timeout = AbortSignal.timeout(timeoutMs);
    const signal = ownSignal ? anySignal([ownSignal, timeout]) : timeout;
    // https://developer.mozilla.org/en-US/docs/Web/API/Window/fetch
    return baseFetch(input, { ...init, signal });
  };
}

/** Turns the body of a refusal into an `ApiRefusal`; any other error (network, timeout, other body) stays as it is. */
function refusalInterceptor(error: unknown, response: Response | undefined): unknown {
  // `response` is missing when no answer came (network, timeout): that error is not a refusal.
  if (response && isRefusalBody(error)) {
    return new ApiRefusal(response.status, error.code, error.detail);
  }
  return error;
}

/**
 * Sets the generated client up: same origin (the web serves the app and the API), a timeout on every request,
 * and a refusal body turned into an `ApiRefusal`. Calling it again on the same client changes nothing more.
 *
 * https://heyapi.dev/openapi-ts/clients/fetch
 */
export function configureApiClient(apiClient: Client = client): void {
  apiClient.setConfig({ baseUrl: "", fetch: fetchWithTimeout(REQUEST_TIMEOUT_MS) });
  if (!apiClient.interceptors.error.exists(refusalInterceptor)) {
    apiClient.interceptors.error.use(refusalInterceptor);
  }
}

/** Whether the request failed without any answer from the babyphone: network error, timeout or abort. */
export function isUnreachable(error: unknown): boolean {
  if (error instanceof TypeError) {
    // `fetch` rejects with a TypeError when the network fails.
    return true;
  }
  return error instanceof DOMException && (error.name === "TimeoutError" || error.name === "AbortError");
}
