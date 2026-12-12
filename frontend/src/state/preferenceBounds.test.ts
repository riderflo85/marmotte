import { describe, expect, it } from "vitest";

import { parseWholeSeconds } from "./preferenceBounds.ts";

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
