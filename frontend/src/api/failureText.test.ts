import { describe, expect, it } from "vitest";

import { failureText } from "./failureText.ts";
import { ApiRefusal, GatewayError } from "./client.ts";

const FALLBACK = "Ça n'a pas marché. Réessaie.";

describe("failureText", () => {
  it("gives the text of the code of a refusal", () => {
    // GIVEN a refusal of the babyphone
    const error = new ApiRefusal(503, "detection_starting", "Detection is starting.");

    // WHEN it is turned into a text
    // THEN the text is the one of its code
    expect(failureText(error, FALLBACK)).toBe("Le micro démarre, encore quelques secondes.");
  });

  it.each([
    ["a network failure", new TypeError("Failed to fetch")],
    ["a timeout", new DOMException("The operation timed out.", "TimeoutError")],
    ["an abort", new DOMException("The operation was aborted.", "AbortError")],
    ["a 502 of the proxy", new GatewayError(502)],
  ])("says the babyphone does not answer: %s", (_case, error) => {
    // GIVEN a request that got no answer
    // WHEN it is turned into a text
    // THEN the babyphone does not answer
    expect(failureText(error, FALLBACK)).toBe("Le babyphone ne répond pas.");
  });

  it("gives the text of the 429 of nginx", () => {
    // GIVEN an address that sends too much, which nginx refuses with a body in the format of the API
    const error = new ApiRefusal(429, "too_many_requests", "Too many requests.");

    // WHEN it is turned into a text
    // THEN the text asks to wait
    expect(failureText(error, FALLBACK)).toBe("Trop de demandes, réessaie dans quelques secondes.");
  });

  it("says the babyphone does not answer in the words of the caller", () => {
    // GIVEN a request that got no answer, and a caller with its own sentence for it
    // WHEN it is turned into a text
    // THEN the sentence of the caller is given
    expect(failureText(new TypeError("Failed to fetch"), FALLBACK, "Pas de réponse.")).toBe("Pas de réponse.");
  });

  it("gives the fallback for anything else", () => {
    // GIVEN an error of another kind (a body that is not a refusal)
    // WHEN it is turned into a text
    // THEN the fallback of the caller is given
    expect(failureText({ detail: [] }, FALLBACK)).toBe(FALLBACK);
    expect(failureText(undefined, FALLBACK)).toBe(FALLBACK);
  });
});
