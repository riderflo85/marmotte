import { describe, expect, it } from "vitest";

import { RefusalCode } from "./generated";
import { refusalText } from "./refusals.ts";

const GENERIC_TEXT = refusalText("a_code_the_app_does_not_know");

describe("refusalText", () => {
  it("gives its own text for every refusal code", () => {
    // GIVEN every refusal code of the API
    const codes = Object.values(RefusalCode);

    // WHEN each one is turned into a text
    const texts = codes.map((code) => refusalText(code));

    // THEN each has a text of its own, different from the generic one and from the others
    expect(codes.length).toBeGreaterThan(0);
    for (const text of texts) {
      expect(text).not.toBe("");
      expect(text).not.toBe(GENERIC_TEXT);
    }
    expect(new Set(texts).size).toBe(codes.length);
  });

  it("gives its own text for a missing object", () => {
    // GIVEN the code of a 404 (not a refusal code)
    // WHEN it is turned into a text
    const text = refusalText("not_found");

    // THEN it has a text of its own
    expect(text).toBe("Introuvable : la liste a peut-être changé.");
  });

  it("gives its own text for too many requests", () => {
    // GIVEN the code that nginx gives when an address sends too much (a 429: not a refusal code of the API)
    // WHEN it is turned into a text
    const text = refusalText("too_many_requests");

    // THEN it has a text of its own
    expect(text).toBe("Trop de demandes, réessaie dans quelques secondes.");
  });

  it("gives the generic text for an unknown code", () => {
    // GIVEN a code the app has no text for
    // WHEN it is turned into a text
    const text = refusalText("a_code_the_app_does_not_know");

    // THEN the generic text is given
    expect(text).toBe("Le babyphone a refusé. Réessaie.");
  });
});
