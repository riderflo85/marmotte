import { describe, expect, it } from "vitest";

import {
  parseOffset,
  parseWholeSeconds,
  TEMPERATURE_OFFSET_MAX_C,
  TEMPERATURE_OFFSET_MIN_C,
} from "./preferenceBounds.ts";

describe("parseWholeSeconds", () => {
  it.each([
    ["30", 30],
    ["600", 600],
    [" 90 ", 90],
    ["0120", 120],
  ])("reads a whole number of seconds inside the bounds: %j", (text, seconds) => {
    // GIVEN a text typed by the parent
    // WHEN it is read with the bounds of the anti-burst pause (30 to 600 s)
    // THEN it is that number
    expect(parseWholeSeconds(text, 30, 600)).toBe(seconds);
  });

  it.each([[""], ["  "], ["29"], ["601"], ["12.5"], ["-40"], ["abc"], ["1e2"], ["40 s"]])(
    "refuses what is not a whole number inside the bounds: %j",
    (text) => {
      // GIVEN a text that is empty, out of the bounds, not whole or not a number
      // WHEN it is read with the bounds of the anti-burst pause (30 to 600 s)
      // THEN there is no value
      expect(parseWholeSeconds(text, 30, 600)).toBeNull();
    },
  );
});

describe("parseOffset", () => {
  it.each([
    ["-0,5", -0.5],
    ["−0,5", -0.5],
    ["0.5", 0.5],
    ["5", 5],
    ["-5", -5],
    [" 1,2 ", 1.2],
    ["0", 0],
    ["+0,5", 0.5],
    ["–0,5", -0.5],
    ["− 0,5", -0.5],
    ["+ 2", 2],
  ])("reads a correction as it is typed on a French phone: %j", (text, offset) => {
    // GIVEN a text typed by the parent
    // WHEN it is read with the bounds of the correction (-5 to 5 °C) / THEN it is that number
    expect(parseOffset(text, TEMPERATURE_OFFSET_MIN_C, TEMPERATURE_OFFSET_MAX_C)).toBe(offset);
  });

  it.each([
    ["0,55"],
    ["5,1"],
    ["-5,1"],
    [""],
    ["abc"],
    ["-"],
    ["0,"],
    [",5"],
    ["+-1"],
    ["0 ,5"],
    ["1 2"],
    ["1e0"],
    ["0x1"],
  ])("refuses what is not a correction: %j", (text) => {
    // GIVEN a text that is empty, out of the bounds, too precise or not a number
    // WHEN it is read / THEN there is no value
    expect(parseOffset(text, TEMPERATURE_OFFSET_MIN_C, TEMPERATURE_OFFSET_MAX_C)).toBeNull();
  });
});
