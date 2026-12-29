import { describe, expect, it } from "vitest";

import { humidityText, temperatureText, timeOfAge } from "./climate.ts";

describe("temperatureText", () => {
  it.each([
    [19.4, "19,4\u00a0°C"],
    [20, "20,0\u00a0°C"],
    [-0.5, "-0,5\u00a0°C"],
  ])("writes one decimal after a comma, and a no-break space before the unit: %d", (value, text) => {
    // GIVEN a temperature as the babyphone sends it
    // WHEN it is written / THEN
    expect(temperatureText(value)).toBe(text);
  });
});

describe("humidityText", () => {
  it("writes a no-break space before the percent", () => {
    // GIVEN / WHEN / THEN
    expect(humidityText(48)).toBe("48\u00a0%");
  });
});

describe("timeOfAge", () => {
  // Built in the time zone of the machine, so that the expected time is the same everywhere.
  const receivedAt = new Date(2026, 11, 29, 14, 32, 40).getTime();

  it.each([
    [0, "14:32"],
    [41, "14:31"],
    [1320, "14:10"],
    [14 * 3600 + 30 * 60, "00:02"],
    [16 * 3600, "22:32"],
  ])("gives the time of the phone, on 24 hours, %d s before the reception", (ageS, time) => {
    // GIVEN an age received at 14:32:40
    // WHEN / THEN
    expect(timeOfAge(receivedAt, ageS)).toBe(time);
  });
});
