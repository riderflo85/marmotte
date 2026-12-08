import { afterAll, describe, expect, it } from "vitest";

import { ApiRefusal } from "../api/client.ts";
import { client } from "../api/generated/client.gen";
import { health, postEnd } from "../api/generated";
import { fakeApi, useFakeApi } from "./fakeApi.ts";

/** An address for the requests: a `Request` refuses a relative address outside a browser. */
const BASE_URL = "http://marmotte.test";

describe("fakeApi", () => {
  it("answers a route with its status and its JSON body", async () => {
    // GIVEN a fake API with one route
    const fetcher = fakeApi({
      "POST /api/modes/sieste": { status: 409, body: { detail: "no", code: "no_recipient" } },
    });

    // WHEN that route is requested
    const response = await fetcher(`${BASE_URL}/api/modes/sieste`, { method: "POST" });

    // THEN it answers the status and the body of the route
    expect(response.status).toBe(409);
    expect(response.headers.get("Content-Type")).toBe("application/json");
    expect(await response.json()).toEqual({ detail: "no", code: "no_recipient" });
  });

  it("answers 200 with no body when the route gives neither", async () => {
    // GIVEN a route with neither a status nor a body
    const fetcher = fakeApi({ "GET /api/health": {} });

    // WHEN it is requested
    const response = await fetcher(`${BASE_URL}/api/health`);

    // THEN the answer is a 200 with an empty body
    expect(response.status).toBe(200);
    expect(await response.text()).toBe("");
  });

  it("calls a route function with the request, and gives its response", async () => {
    // GIVEN a route that is a function reading the request
    const fetcher = fakeApi({
      "POST /api/live/offer": async (request) => Response.json({ sdp: await request.text() }, { status: 201 }),
    });

    // WHEN that route is requested with a body
    const response = await fetcher(`${BASE_URL}/api/live/offer`, { method: "POST", body: "offer" });

    // THEN the function answered
    expect(response.status).toBe(201);
    expect(await response.json()).toEqual({ sdp: "offer" });
  });

  it("ignores the query string when it finds the route", async () => {
    // GIVEN a route without a query string
    const fetcher = fakeApi({ "GET /api/state": { body: { ok: true } } });

    // WHEN it is requested with one
    const response = await fetcher(`${BASE_URL}/api/state?x=1`);

    // THEN the route answers
    expect(await response.json()).toEqual({ ok: true });
  });

  it("rejects a request that has no route, and says which", async () => {
    // GIVEN a fake API without the route of the request
    const fetcher = fakeApi({ "GET /api/state": {} });

    // WHEN that request is sent
    const request = fetcher(`${BASE_URL}/api/modes/end`, { method: "POST" });

    // THEN it fails with the method and the path
    await expect(request).rejects.toThrow("POST /api/modes/end");
  });
});

describe("useFakeApi", () => {
  /** The configuration of the generated client before any test (read while the tests are collected). */
  const initial = client.getConfig();

  // `useFakeApi` restores the configuration when each test ends (`onTestFinished`, which runs after the `afterEach`
  // hooks): it can only be read once the tests that used it are over, whatever their order.
  afterAll(() => {
    // THEN the generated client has the address and the `fetch` it had before the tests
    expect(client.getConfig().baseUrl).toBe(initial.baseUrl);
    expect(client.getConfig().fetch).toBe(initial.fetch);
  });

  it("answers the requests of the generated client", async () => {
    // GIVEN a fake API set for this test
    useFakeApi({ "GET /api/health": { body: { status: "ok", version: "1.2.3" } } });

    // WHEN the generated client asks for the health
    const { data } = await health();

    // THEN it gets the answer of the fake API
    expect(data).toEqual({ status: "ok", version: "1.2.3" });
  });

  it("turns a refusal into an ApiRefusal, as the app does", async () => {
    // GIVEN a fake API that refuses the end of the service
    useFakeApi({
      "POST /api/modes/end": { status: 409, body: { detail: "Rien à terminer.", code: "not_in_service" } },
    });

    // WHEN the generated client asks for it
    const { error } = await postEnd();

    // THEN the refusal is an ApiRefusal with its code
    expect(error).toBeInstanceOf(ApiRefusal);
    expect(error).toMatchObject({ status: 409, code: "not_in_service" });
  });

  // `it.fails` passes when the test fails: the request below has no route, so `useFakeApi` must fail it,
  // even though the code under test catches the error of the request.
  it.fails("fails the test when a request has no route, even if the error is caught", async () => {
    // GIVEN a fake API without the route of the request
    useFakeApi({});

    // WHEN the request is sent and its failure is caught
    await health().catch(() => undefined);
  });
});
