import { describe, expect, it } from "vitest";

import { certificateText } from "./certificateText.ts";

describe("certificateText", () => {
  it.each([
    [13, "Le certificat du babyphone expire dans 13 jours. Laisse-le branché sur un réseau qui a internet."],
    [1, "Le certificat du babyphone expire dans 1 jour. Laisse-le branché sur un réseau qui a internet."],
    [0, "Le certificat du babyphone expire aujourd'hui. Laisse-le branché sur un réseau qui a internet."],
  ])("tells %i days left", (days, expected) => {
    // GIVEN a certificate whose renewal is late, with some days left
    // WHEN the text of the alert is written
    // THEN it counts the days (singular for one), and says today when none is left
    expect(certificateText(days)).toBe(expected);
  });
});
