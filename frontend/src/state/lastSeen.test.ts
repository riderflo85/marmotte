import { describe, expect, it } from "vitest";

import { lastSeenText } from "./lastSeen.ts";

const NOW = Date.parse("2026-12-10T12:00:00.000Z");
const MINUTE = 60_000;
const HOUR = 60 * MINUTE;

describe("lastSeenText", () => {
  it.each([
    [0, "Vu à l'instant"],
    [HOUR + 59 * MINUTE, "Vu à l'instant"],
    [2 * HOUR, "Vu il y a 2 heures"],
    [47 * HOUR + 59 * MINUTE, "Vu il y a 47 heures"],
    [48 * HOUR, "Vu il y a 2 jours"],
    [8 * 24 * HOUR, "Vu il y a 8 jours"],
    // The clock of the phone is late, or was set back.
    [-3 * HOUR, "Vu à l'instant"],
  ])("says how long ago %i ms is", (ago, text) => {
    // GIVEN a date, WHEN, THEN
    expect(lastSeenText(new Date(NOW - ago).toISOString(), NOW)).toBe(text);
  });
});
