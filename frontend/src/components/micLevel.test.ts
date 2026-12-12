import { describe, expect, it } from "vitest";

import { levelPercent, MIC_TEST_RETRY_MS } from "./micLevel.ts";

describe("levelPercent", () => {
  it("maps -60..0 dB to 0..100 and clamps", () => {
    // GIVEN levels at the two ends of the gauge, in the middle, and beyond them
    // WHEN each is turned into a percentage
    // THEN -60 dB is empty, 0 dB is full, -30 dB is half, and what is out of the range stays at its end
    expect(levelPercent(-60)).toBe(0);
    expect(levelPercent(0)).toBe(100);
    expect(levelPercent(-30)).toBeCloseTo(50);
    expect(levelPercent(-45)).toBeCloseTo(25);
    expect(levelPercent(-90)).toBe(0);
    expect(levelPercent(-Infinity)).toBe(0);
    expect(levelPercent(6)).toBe(100);
  });

  it("gives an empty gauge when there is no level", () => {
    // GIVEN a babyphone that has no level to give (the detection is not running)
    // WHEN the level is turned into a percentage
    // THEN the gauge is empty
    expect(levelPercent(null)).toBe(0);
    expect(levelPercent(Number.NaN)).toBe(0);
  });
});

describe("MIC_TEST_RETRY_MS", () => {
  it("waits 3 s before asking again", () => {
    // GIVEN the delay between two tries while the detection starts
    // THEN it is 3 s
    expect(MIC_TEST_RETRY_MS).toBe(3_000);
  });
});
