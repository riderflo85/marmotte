import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import {
  cleanDeviceName,
  getDeviceName,
  getPhoneId,
  isWelcomeDone,
  limitDeviceName,
  MAX_DEVICE_NAME_LENGTH,
  PHONE_ID_KEY,
  setDeviceName,
  setPhoneId,
  setWelcomeDone,
  WELCOME_DONE_KEY,
} from "./identity.ts";

describe("the identity of the device", () => {
  beforeEach(() => {
    localStorage.clear();
  });

  afterEach(() => {
    vi.restoreAllMocks();
    localStorage.clear();
  });

  it("stores and reads each key", () => {
    // GIVEN an empty storage
    // THEN nothing is known of the device
    expect(getPhoneId(localStorage)).toBeNull();
    expect(getDeviceName(localStorage)).toBeNull();
    expect(isWelcomeDone(localStorage)).toBe(false);

    // WHEN the phone id, the name and the end of the first launch are stored
    setPhoneId(localStorage, 7);
    setDeviceName(localStorage, "Salon");
    setWelcomeDone(localStorage);

    // THEN each one is read back, under its own key
    expect(getPhoneId(localStorage)).toBe(7);
    expect(getDeviceName(localStorage)).toBe("Salon");
    expect(isWelcomeDone(localStorage)).toBe(true);
    expect(localStorage.getItem("marmotte.phoneId")).toBe("7");
    expect(localStorage.getItem("marmotte.deviceName")).toBe("Salon");
    expect(localStorage.getItem("marmotte.welcomeDone")).toBe("true");
  });

  it("replaces the phone id when the babyphone gives another one", () => {
    // GIVEN a stored phone id
    setPhoneId(localStorage, 7);

    // WHEN another one is stored
    setPhoneId(localStorage, 12);

    // THEN the last one is kept
    expect(getPhoneId(localStorage)).toBe(12);
  });

  it.each([["abc"], [""], ["1.5"], ["-3"], ["0"]])(
    "a stored phone id that is not an identifier is ignored: %j",
    (raw) => {
      // GIVEN a phone id that nobody could have stored
      localStorage.setItem(PHONE_ID_KEY, raw);

      // WHEN it is read
      // THEN it is unknown
      expect(getPhoneId(localStorage)).toBeNull();
    },
  );

  it("an end of the first launch other than the one stored is not the end", () => {
    // GIVEN a marker with another value
    localStorage.setItem(WELCOME_DONE_KEY, "yes");

    // WHEN it is read
    // THEN the first launch is not done
    expect(isWelcomeDone(localStorage)).toBe(false);
  });

  it("goes on when the storage refuses to read or to write", () => {
    // GIVEN a storage that throws (full, or private mode)
    const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
      throw new DOMException("denied", "SecurityError");
    });
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new DOMException("full", "QuotaExceededError");
    });

    // WHEN the identity is read and written
    // THEN nothing is thrown: the device is just unknown
    expect(getPhoneId(localStorage)).toBeNull();
    expect(getDeviceName(localStorage)).toBeNull();
    expect(isWelcomeDone(localStorage)).toBe(false);
    expect(() => setPhoneId(localStorage, 3)).not.toThrow();
    expect(() => setDeviceName(localStorage, "Salon")).not.toThrow();
    expect(() => setWelcomeDone(localStorage)).not.toThrow();
    // AND each failure is logged for the developer
    expect(warn).toHaveBeenCalledTimes(6);
  });
});

describe("the name of a device", () => {
  it("has 40 characters at most, as the name of a phone at the babyphone", () => {
    // THEN the limit is the one of `Phone.name`
    expect(MAX_DEVICE_NAME_LENGTH).toBe(40);
  });

  it("keeps the first 40 characters of what was typed or pasted", () => {
    // GIVEN a text longer than a name can be, and a short one
    const long = "x".repeat(45);

    // THEN only the first 40 are kept, and a short text is left alone
    expect(limitDeviceName(long)).toBe("x".repeat(40));
    expect(limitDeviceName("Salon")).toBe("Salon");
  });

  it("is the text without the spaces around it, and nothing when only spaces were typed", () => {
    // THEN the spaces around go, those inside stay, and spaces alone are no name
    expect(cleanDeviceName("  Chambre des parents ")).toBe("Chambre des parents");
    expect(cleanDeviceName("    ")).toBe("");
  });
});
