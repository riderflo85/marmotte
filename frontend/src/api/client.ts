import type { ErrorOut } from "./generated";
import type { Client } from "./generated/client";
import { client } from "./generated/client.gen";

/** How long an ordinary request to the babyphone may take before it counts as unanswered. */
export const REQUEST_TIMEOUT_MS = 8_000;

/** How long the live offer may take: go2rtc waits for the end of the candidates gathering before it answers. */
export const OFFER_TIMEOUT_MS = 25_000;

/**
 * How long a way into the nest may take: the babyphone tries the codes one at a time, so that a right one may wait behind
 * others.
 */
export const PAIRING_TIMEOUT_MS = 60_000;

/**
 * Whether an error is what the API answers when it refuses (401, 403, 409, 429, 503) or cannot find something (404):
 * `ErrorOut`.
 */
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
  /** Seconds to wait before trying again, when there were too many tries. */
  readonly retryAfterS: number | null;
  /** Name of the device unused for the longest time, when the nest is full. */
  readonly phoneName: string | null;
  /** A free name to offer, when a person already has the one asked. */
  readonly suggestedName: string | null;

  // No parameter properties: `erasableSyntaxOnly` refuses them.
  constructor(
    status: number,
    code: string,
    detail: string,
    retryAfterS: number | null = null,
    phoneName: string | null = null,
    suggestedName: string | null = null,
  ) {
    super(detail);
    this.name = "ApiRefusal";
    this.status = status;
    this.code = code;
    this.detail = detail;
    this.retryAfterS = retryAfterS;
    this.phoneName = phoneName;
    this.suggestedName = suggestedName;
  }
}

/**
 * Whether the babyphone refused a request because it does not know this device (any more): 401 with the code
 * `not_paired`, and nothing else. A cut, a restart or another refusal must never read as a removal.
 */
export function isNotPaired(error: unknown): boolean {
  return error instanceof ApiRefusal && error.status === 401 && error.code === "not_paired";
}

/** What hears of a `not_paired` refusal (`onNotPaired`). */
let notPairedListener: () => void = () => {};

/** Calls `listener` at each `not_paired` refusal of a request (`isNotPaired`); gives the function that stops it. */
export function onNotPaired(listener: () => void): () => void {
  notPairedListener = listener;
  return () => {
    notPairedListener = () => {};
  };
}

/** How many times the device was paired since the app started, and at which count each request was sent. */
let pairings = 0;
const sentAt = new WeakMap<Request, number>();

/**
 * The device has just been paired: a `not_paired` answer to a request sent before says nothing any more, and must not
 * unpair it again.
 */
export function forgetEarlierRefusals(): void {
  pairings += 1;
}

function stampInterceptor(request: Request): Request {
  sentAt.set(request, pairings);
  return request;
}

/** The statuses with which nginx answers when the web service does not: 502 (stopped), 504 (too slow). */
const GATEWAY_STATUSES = [502, 504];

/**
 * A request that nginx answered for a web service that did not: 502 or 504, with an HTML page of nginx, not the
 * `ErrorOut` of the API. For the app it is a babyphone that does not answer (`isUnreachable`). A 503 stays a refusal of
 * the API when it carries `ErrorOut` (the API uses it for its own refusals).
 */
export class GatewayError extends Error {
  readonly status: number;

  // No parameter properties: `erasableSyntaxOnly` refuses them.
  constructor(status: number) {
    super(`The web service of the babyphone did not answer (${status}).`);
    this.name = "GatewayError";
    this.status = status;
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

/**
 * Turns a 502 or a 504 into a `GatewayError`, whatever its body (the status decides, before the body is read: the body
 * of nginx is HTML), and the body of a refusal into an `ApiRefusal`; any other error (network, timeout, other body)
 * stays as it is.
 */
function refusalInterceptor(error: unknown, response: Response | undefined, request?: Request): unknown {
  // `response` is missing when no answer came (network, timeout): that error is not a refusal.
  if (response && GATEWAY_STATUSES.includes(response.status)) {
    return new GatewayError(response.status);
  }
  if (response && isRefusalBody(error)) {
    const refusal = new ApiRefusal(
      response.status,
      error.code,
      error.detail,
      error.retry_after_s,
      error.phone_name,
      error.suggested_name,
    );
    const stale = request !== undefined && (sentAt.get(request) ?? pairings) !== pairings;
    if (isNotPaired(refusal) && !stale) {
      notPairedListener();
    }
    return refusal;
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
  if (!apiClient.interceptors.request.exists(stampInterceptor)) {
    apiClient.interceptors.request.use(stampInterceptor);
  }
  if (!apiClient.interceptors.error.exists(refusalInterceptor)) {
    apiClient.interceptors.error.use(refusalInterceptor);
  }
}

/** Whether the request failed without any answer: network error, timeout, abort or `GatewayError` (502, 504). */
export function isUnreachable(error: unknown): boolean {
  if (error instanceof TypeError) {
    // `fetch` rejects with a TypeError when the network fails.
    return true;
  }
  if (error instanceof GatewayError) {
    return true;
  }
  return error instanceof DOMException && (error.name === "TimeoutError" || error.name === "AbortError");
}
