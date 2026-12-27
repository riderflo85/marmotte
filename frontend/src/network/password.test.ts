import { describe, expect, it } from "vitest";

import { isWifiPassword } from "./password.ts";

describe("isWifiPassword", () => {
  it("counts UTF-8 bytes, as NetworkManager does", () => {
    expect(isWifiPassword("é".repeat(4))).toBe(true);
    expect(isWifiPassword("é".repeat(31) + "a")).toBe(true);
    expect(isWifiPassword("é".repeat(32))).toBe(false);
    expect(isWifiPassword("é".repeat(63))).toBe(false);
    expect(isWifiPassword("0".repeat(64))).toBe(true);
  });
});
