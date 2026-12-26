import { describe, expect, it } from "vitest";

import { signalBars } from "./signal.ts";

describe("signalBars", () => {
  it.each([
    [81, 4],
    [80, 3],
    [56, 3],
    [55, 2],
    [31, 2],
    [30, 1],
    [6, 1],
    [5, 0],
    [0, 0],
  ])("gives %i %% the bars %i", (signal, bars) => {
    expect(signalBars(signal)).toBe(bars);
  });
});
