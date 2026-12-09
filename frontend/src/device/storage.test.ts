import { afterEach, describe, expect, it, vi } from "vitest";

import { deviceStorage } from "./storage.ts";

describe("deviceStorage", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("gives the local storage of the browser", () => {
    // GIVEN a browser with its storage
    // WHEN the storage of the device is asked for
    // THEN it is the local storage of the page
    expect(deviceStorage()).toBe(window.localStorage);
  });

  it("gives null, and logs it, where the browser refuses the storage", () => {
    // GIVEN a browser that throws when the storage is read (cookies blocked)
    const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
    vi.spyOn(window, "localStorage", "get").mockImplementation(() => {
      throw new DOMException("The operation is insecure.", "SecurityError");
    });

    // WHEN the storage of the device is asked for
    // THEN nothing is thrown: there is no storage, and the failure is logged
    expect(deviceStorage()).toBeNull();
    expect(warn).toHaveBeenCalledTimes(1);
  });
});
