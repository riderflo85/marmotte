import { describe, expect, it, vi } from "vitest";

import { ApiRefusal, GatewayError } from "../api/client.ts";
import { enterNest } from "./enterNest.ts";

const PAIRED = { phone_id: 3, receives_alerts: true };

describe("enterNest", () => {
  it("gives what the babyphone answered, without checking anything", async () => {
    // GIVEN a babyphone that lets the device in
    const check = vi.fn(() => Promise.resolve());

    // WHEN, THEN
    expect(await enterNest(() => Promise.resolve(PAIRED), check)).toEqual({ kind: "paired", paired: PAIRED });
    expect(check).not.toHaveBeenCalled();
  });

  it("gives a refusal with what it carries", async () => {
    // GIVEN a babyphone that asks to wait
    const refusal = new ApiRefusal(429, "too_many_attempts", "x", 120);
    const check = vi.fn(() => Promise.resolve());

    // WHEN
    const entry = await enterNest(() => Promise.reject(refusal), check);

    // THEN a refusal is an answer: nothing to check
    expect(entry).toEqual({ kind: "refused", refusal });
    expect(check).not.toHaveBeenCalled();
  });

  it.each([
    ["a timeout", new DOMException("slow", "TimeoutError")],
    ["a cut network", new TypeError("Failed to fetch")],
    ["a 504 of nginx", new GatewayError(504)],
  ])("after %s, a state that answers says the device is paired", async (_, error) => {
    // GIVEN no answer to the pairing, and a state that answers
    const check = vi.fn(() => Promise.resolve());

    // WHEN, THEN
    expect(await enterNest(() => Promise.reject(error), check)).toEqual({ kind: "paired", paired: null });
    expect(check).toHaveBeenCalledTimes(1);
  });

  it("after a timeout, a state that refuses or does not answer leaves it unconfirmed", async () => {
    // GIVEN no answer at all
    const timeout = () => Promise.reject(new DOMException("slow", "TimeoutError"));

    // WHEN, THEN
    expect(await enterNest(timeout, () => Promise.reject(new ApiRefusal(401, "not_paired", "x")))).toEqual({
      kind: "unconfirmed",
    });
  });

  it("any other failure is a failure", async () => {
    // GIVEN an answer that is neither a refusal nor silence (a 422, a 500)
    const check = vi.fn(() => Promise.resolve());

    // WHEN, THEN
    expect(await enterNest(() => Promise.reject("Server Error"), check)).toEqual({ kind: "failed" });
    expect(check).not.toHaveBeenCalled();
  });
});
