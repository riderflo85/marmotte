import { afterEach, describe, expect, it, vi } from "vitest";

import { openApp, provideOpening } from "./services.ts";

afterEach(() => {
  provideOpening(null);
  vi.restoreAllMocks();
});

describe("openApp", () => {
  it("says so in the console, and does nothing, when no opening was provided", async () => {
    // GIVEN an app whose opening was never wired (a wiring mistake)
    provideOpening(null);
    const warn = vi.spyOn(console, "warn").mockImplementation(() => {});

    // WHEN a screen asks for the opening
    await openApp();

    // THEN the mistake is said, and the screen did not break
    expect(warn).toHaveBeenCalledWith(expect.stringContaining("not wired"));
  });

  it("applies the opening that was provided", async () => {
    // GIVEN an opening
    const open = vi.fn<() => Promise<void>>().mockResolvedValue();
    provideOpening({ open });
    const warn = vi.spyOn(console, "warn").mockImplementation(() => {});

    // WHEN a screen asks for the opening
    await openApp();

    // THEN it was applied, with nothing said
    expect(open).toHaveBeenCalledTimes(1);
    expect(warn).not.toHaveBeenCalled();
  });

  it("gives the failure of the opening to the caller", async () => {
    // GIVEN an opening that fails
    provideOpening({ open: () => Promise.reject(new Error("router down")) });

    // WHEN a screen asks for the opening
    // THEN the caller gets the failure (the welcome screen logs it)
    await expect(openApp()).rejects.toThrow("router down");
  });
});
