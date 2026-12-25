import { afterEach, beforeEach, describe, expect, it, onTestFinished, vi } from "vitest";

import {
  ApiRefusal,
  configureApiClient,
  fetchWithTimeout,
  GatewayError,
  isUnreachable,
  onNotPaired,
  REQUEST_TIMEOUT_MS,
} from "./client.ts";
import { createClient, createConfig } from "./generated/client";
import { postSieste } from "./generated";

/** An address for the requests of the tests: a `Request` refuses a relative address outside a browser. */
const TEST_BASE_URL = "http://marmotte.test";

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

/** A `fetch` that never answers, and rejects with the reason of the signal it was given once it aborts (as a real one). */
function neverAnswers(): typeof fetch {
  return (_input, init) =>
    new Promise<Response>((_resolve, reject) => {
      const signal = init?.signal;
      if (signal?.aborted) {
        reject(signal.reason);
        return;
      }
      signal?.addEventListener("abort", () => reject(signal.reason));
    });
}

describe("fetchWithTimeout", () => {
  it("aborts a request after the timeout", async () => {
    // GIVEN a fetch that never answers, and a timeout of 10 ms
    const guarded = fetchWithTimeout(10, neverAnswers());

    // WHEN a request is sent
    const request = guarded(`${TEST_BASE_URL}/api/state`);

    // THEN it fails with a TimeoutError
    await expect(request).rejects.toMatchObject({ name: "TimeoutError" });
  });

  it("aborts a request when its own signal aborts", async () => {
    // GIVEN a request with a signal of its own, and a long timeout
    const guarded = fetchWithTimeout(60_000, neverAnswers());
    const controller = new AbortController();
    const request = guarded(`${TEST_BASE_URL}/api/state`, { signal: controller.signal });

    // WHEN the caller aborts it
    controller.abort();

    // THEN it fails with an AbortError, not with the timeout
    await expect(request).rejects.toMatchObject({ name: "AbortError" });
  });

  it("takes the signal of a Request too", async () => {
    // GIVEN a Request carrying a signal (the way the generated client calls fetch), and a long timeout
    const guarded = fetchWithTimeout(60_000, neverAnswers());
    const controller = new AbortController();
    const request = guarded(new Request(`${TEST_BASE_URL}/api/state`, { signal: controller.signal }));

    // WHEN the caller aborts it
    controller.abort();

    // THEN it fails with an AbortError
    await expect(request).rejects.toMatchObject({ name: "AbortError" });
  });

  it("gives the answer of the fetch it wraps", async () => {
    // GIVEN a fetch that answers at once
    const answer = jsonResponse(200, {});
    const guarded = fetchWithTimeout(REQUEST_TIMEOUT_MS, () => Promise.resolve(answer));

    // WHEN a request is sent
    const response = await guarded(`${TEST_BASE_URL}/api/state`);

    // THEN the answer comes through
    expect(response).toBe(answer);
  });

  describe("without AbortSignal.any", () => {
    // `AbortSignal.any` is missing before iOS 17.4.
    const original = Object.getOwnPropertyDescriptor(AbortSignal, "any");

    beforeEach(() => {
      Object.defineProperty(AbortSignal, "any", { value: undefined, configurable: true, writable: true });
    });

    afterEach(() => {
      if (original) {
        Object.defineProperty(AbortSignal, "any", original);
      }
    });

    it("still aborts a request after the timeout", async () => {
      // GIVEN a browser without AbortSignal.any, a request with a signal of its own and a timeout of 10 ms
      expect(AbortSignal.any).toBeUndefined();
      const guarded = fetchWithTimeout(10, neverAnswers());

      // WHEN a request that never gets an answer is sent
      const request = guarded(`${TEST_BASE_URL}/api/state`, { signal: new AbortController().signal });

      // THEN it fails with a TimeoutError, the reason of the timeout signal
      await expect(request).rejects.toMatchObject({ name: "TimeoutError" });
    });

    it("still aborts a request when its own signal aborts", async () => {
      // GIVEN a browser without AbortSignal.any, and a long timeout
      const guarded = fetchWithTimeout(60_000, neverAnswers());
      const controller = new AbortController();
      const request = guarded(new Request(`${TEST_BASE_URL}/api/state`, { signal: controller.signal }));

      // WHEN the caller aborts it
      controller.abort();

      // THEN it fails with the reason of the caller's signal
      await expect(request).rejects.toMatchObject({ name: "AbortError" });
    });

    it("aborts at once a request whose own signal is already aborted", async () => {
      // GIVEN a browser without AbortSignal.any, and a signal that is already aborted
      const guarded = fetchWithTimeout(60_000, neverAnswers());
      const controller = new AbortController();
      controller.abort(new DOMException("Gone.", "AbortError"));

      // WHEN a request is sent with it
      const request = guarded(`${TEST_BASE_URL}/api/state`, { signal: controller.signal });

      // THEN it fails at once with that reason
      await expect(request).rejects.toMatchObject({ name: "AbortError", message: "Gone." });
    });
  });
});

describe("configureApiClient", () => {
  const fetchMock = vi.fn<typeof fetch>();

  beforeEach(() => {
    vi.stubGlobal("fetch", fetchMock);
  });

  afterEach(() => {
    fetchMock.mockReset();
    vi.unstubAllGlobals();
  });

  function configuredClient() {
    const apiClient = createClient(createConfig());
    configureApiClient(apiClient);
    apiClient.setConfig({ baseUrl: TEST_BASE_URL });
    return apiClient;
  }

  /** What `onNotPaired` hears of one request to a babyphone whose answer is `answer`. */
  async function unpairedCalls(answer: () => Promise<Response>): Promise<number> {
    fetchMock.mockImplementation(answer);
    const listener = vi.fn();
    onTestFinished(onNotPaired(listener));
    const apiClient = createClient(createConfig());
    configureApiClient(apiClient);
    apiClient.setConfig({ baseUrl: TEST_BASE_URL });
    await postSieste({ client: apiClient, body: {} }).catch(() => {});
    return listener.mock.calls.length;
  }

  it("a 401 not_paired marks the device unpaired", async () => {
    // GIVEN a babyphone that no longer knows this device
    const answer = async () => jsonResponse(401, { detail: "x", code: "not_paired" });

    // WHEN any request is made, THEN the app hears it
    expect(await unpairedCalls(answer)).toBe(1);
  });

  it.each<[string, () => Promise<Response>]>([
    ["a 502 leaves the device paired", async () => new Response("<html></html>", { status: 502 })],
    ["a network failure leaves the device paired", () => Promise.reject(new TypeError("Failed to fetch"))],
    ["a timeout leaves the device paired", () => Promise.reject(new DOMException("x", "TimeoutError"))],
    ["a 401 of another code leaves the device paired", async () => jsonResponse(401, { detail: "x", code: "other" })],
    ["a 403 not_paired leaves the device paired", async () => jsonResponse(403, { detail: "x", code: "not_paired" })],
  ])("%s", async (_name, answer) => {
    // GIVEN a failure that says nothing of a removal
    // WHEN a request is made, THEN the device stays as it was
    expect(await unpairedCalls(answer)).toBe(0);
  });

  it("turns a 409 body into an ApiRefusal", async () => {
    // GIVEN a babyphone that refuses the Sieste with a 409
    fetchMock.mockResolvedValue(jsonResponse(409, { detail: "x", code: "no_recipient" }));
    const client = configuredClient();

    // WHEN the Sieste is asked
    const error = await postSieste({ client, body: {}, throwOnError: true }).catch((caught: unknown) => caught);

    // THEN the refusal is an ApiRefusal that carries the status, the code and the sentence
    expect(error).toBeInstanceOf(ApiRefusal);
    expect(error).toMatchObject({ status: 409, code: "no_recipient", detail: "x" });
  });

  it("keeps the wait and the device name of a refusal", async () => {
    // GIVEN a babyphone that refuses with the seconds to wait and the name of a device
    const body = {
      detail: "Wait.",
      code: "too_many_attempts",
      retry_after_s: 300,
      phone_name: "iPad",
      suggested_name: "Parent B (1)",
    };
    fetchMock.mockResolvedValue(jsonResponse(429, body));
    const client = configuredClient();

    // WHEN a request is refused
    const error = await postSieste({ client, body: {}, throwOnError: true }).catch((caught: unknown) => caught);

    // THEN the refusal carries both
    expect(error).toMatchObject({ retryAfterS: 300, phoneName: "iPad", suggestedName: "Parent B (1)" });
  });

  it("a 503 body becomes an ApiRefusal too", async () => {
    // GIVEN a babyphone that answers 503 with a refusal body
    fetchMock.mockResolvedValue(jsonResponse(503, { detail: "No camera.", code: "live_unavailable" }));
    const client = configuredClient();

    // WHEN the Sieste is asked
    const error = await postSieste({ client, body: {}, throwOnError: true }).catch((caught: unknown) => caught);

    // THEN the refusal is an ApiRefusal
    expect(error).toBeInstanceOf(ApiRefusal);
    expect(error).toMatchObject({ status: 503, code: "live_unavailable", detail: "No camera." });
  });

  it("leaves an error without a refusal body as it is", async () => {
    // GIVEN a 422 whose body is not a refusal ({detail, code} of strings)
    fetchMock.mockResolvedValue(jsonResponse(422, { detail: [{ msg: "bad" }] }));
    const client = configuredClient();

    // WHEN the Sieste is asked
    const error = await postSieste({ client, body: {}, throwOnError: true }).catch((caught: unknown) => caught);

    // THEN the error is not an ApiRefusal
    expect(error).not.toBeInstanceOf(ApiRefusal);
    expect(error).toEqual({ detail: [{ msg: "bad" }] });
  });

  it("leaves a network error as it is", async () => {
    // GIVEN a network that fails
    const networkError = new TypeError("Failed to fetch");
    fetchMock.mockRejectedValue(networkError);
    const client = configuredClient();

    // WHEN the Sieste is asked
    const error = await postSieste({ client, body: {}, throwOnError: true }).catch((caught: unknown) => caught);

    // THEN the TypeError comes through, and the app can tell the babyphone is unreachable
    expect(error).toBe(networkError);
    expect(isUnreachable(error)).toBe(true);
  });

  it.each([502, 504])("counts a 502 or a 504 as unreachable: %i", async (status) => {
    // GIVEN nginx in front of a web service that is stopped: it answers with an HTML page, not the JSON of the API
    fetchMock.mockResolvedValue(
      new Response("<html>Gateway error</html>", { status, headers: { "Content-Type": "text/html" } }),
    );
    const client = configuredClient();

    // WHEN the Sieste is asked
    const error = await postSieste({ client, body: {}, throwOnError: true }).catch((caught: unknown) => caught);

    // THEN the error is a GatewayError with the status, and the babyphone counts as not answering
    expect(error).toBeInstanceOf(GatewayError);
    expect(error).not.toBeInstanceOf(ApiRefusal);
    expect(error).toMatchObject({ status });
    expect(isUnreachable(error)).toBe(true);
  });

  it("decides a 502 on its status, before reading the body", async () => {
    // GIVEN a 502 whose body has the shape of a refusal of the API
    fetchMock.mockResolvedValue(jsonResponse(502, { detail: "x", code: "no_recipient" }));
    const client = configuredClient();

    // WHEN the Sieste is asked
    const error = await postSieste({ client, body: {}, throwOnError: true }).catch((caught: unknown) => caught);

    // THEN it is a GatewayError, not an ApiRefusal
    expect(error).toBeInstanceOf(GatewayError);
  });

  it("gives every request a signal that aborts after the timeout of the requests", async () => {
    // GIVEN a configured client, a fetch that records the signal it is given, and a spy on the timeout signal
    const timeout = vi.spyOn(AbortSignal, "timeout");
    fetchMock.mockResolvedValue(jsonResponse(200, {}));
    const client = configuredClient();

    // WHEN a request is sent
    await postSieste({ client, body: {} });

    // THEN the timeout of the requests was asked, and the signal given to fetch has not aborted yet
    expect(timeout).toHaveBeenCalledWith(REQUEST_TIMEOUT_MS);
    const [, init] = fetchMock.mock.calls[0];
    expect(init?.signal?.aborted).toBe(false);
    timeout.mockRestore();
  });

  it("leaves a body that is not JSON as the text the babyphone sent", async () => {
    // GIVEN a server that answers 500 with an HTML page
    fetchMock.mockResolvedValue(
      new Response("<html>Internal Server Error</html>", { status: 500, headers: { "Content-Type": "text/html" } }),
    );
    const client = configuredClient();

    // WHEN the Sieste is asked
    const error = await postSieste({ client, body: {}, throwOnError: true }).catch((caught: unknown) => caught);

    // THEN the caller gets the raw text, not an ApiRefusal, and it is not "unreachable" (an answer came)
    expect(error).not.toBeInstanceOf(ApiRefusal);
    expect(error).toBe("<html>Internal Server Error</html>");
    expect(isUnreachable(error)).toBe(false);
  });

  it("gives an empty object for an error answer without a body", async () => {
    // GIVEN a babyphone that answers 500 with nothing
    fetchMock.mockResolvedValue(new Response(null, { status: 500 }));
    const client = configuredClient();

    // WHEN the Sieste is asked
    const error = await postSieste({ client, body: {}, throwOnError: true }).catch((caught: unknown) => caught);

    // THEN the caller gets an empty object (the generated client's stand-in), not an ApiRefusal
    expect(error).not.toBeInstanceOf(ApiRefusal);
    expect(error).toEqual({});
    expect(isUnreachable(error)).toBe(false);
  });

  it("converts a refusal once when the client is configured twice", async () => {
    // GIVEN a client configured twice, and a babyphone that refuses with a 409
    fetchMock.mockResolvedValue(jsonResponse(409, { detail: "x", code: "no_recipient" }));
    const client = createClient(createConfig());
    configureApiClient(client);
    configureApiClient(client);
    client.setConfig({ baseUrl: TEST_BASE_URL });

    // WHEN the Sieste is asked
    const error = await postSieste({ client, body: {}, throwOnError: true }).catch((caught: unknown) => caught);

    // THEN there is one error interceptor, and the refusal is one ApiRefusal
    expect(client.interceptors.error.fns.filter(Boolean)).toHaveLength(1);
    expect(error).toBeInstanceOf(ApiRefusal);
    expect(error).toMatchObject({ status: 409, code: "no_recipient", detail: "x" });
  });
});

describe("isUnreachable", () => {
  it("is true for a network error and a timeout, false for an ApiRefusal", () => {
    // GIVEN the errors a request can end with
    const networkError = new TypeError("Failed to fetch");
    const timeout = new DOMException("The operation timed out.", "TimeoutError");
    const abort = new DOMException("The operation was aborted.", "AbortError");
    const refusal = new ApiRefusal(409, "no_recipient", "x");

    // WHEN each is asked whether it means an unreachable babyphone
    // THEN a network error, a timeout, an abort and a gateway error do, a refusal (the babyphone answered) does not
    expect(isUnreachable(networkError)).toBe(true);
    expect(isUnreachable(timeout)).toBe(true);
    expect(isUnreachable(abort)).toBe(true);
    expect(isUnreachable(new GatewayError(502))).toBe(true);
    expect(isUnreachable(refusal)).toBe(false);
    expect(isUnreachable({ detail: "x", code: "y" })).toBe(false);
    expect(isUnreachable(undefined)).toBe(false);
  });
});
