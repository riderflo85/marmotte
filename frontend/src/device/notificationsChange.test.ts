import { describe, expect, it, vi } from "vitest";

import { notifyNotificationsChanged, subscribeToNotificationsChange } from "./notificationsChange.ts";

describe("the change of the notifications", () => {
  it("tells every listener, until it stops", () => {
    // GIVEN two screens that follow the notifications
    const first = vi.fn();
    const second = vi.fn();
    const stopFirst = subscribeToNotificationsChange(first);
    const stopSecond = subscribeToNotificationsChange(second);

    // WHEN the notifications change
    notifyNotificationsChanged();

    // THEN both hear of it
    expect(first).toHaveBeenCalledTimes(1);
    expect(second).toHaveBeenCalledTimes(1);

    // WHEN the first screen goes away and they change again
    stopFirst();
    notifyNotificationsChanged();

    // THEN only the second hears of it
    expect(first).toHaveBeenCalledTimes(1);
    expect(second).toHaveBeenCalledTimes(2);
    stopSecond();
  });

  it("a listener that stops itself while it is told does not hide the change from the others", () => {
    // GIVEN a listener that stops as soon as it is told, and one that follows it
    const second = vi.fn();
    const stopFirst = subscribeToNotificationsChange(() => stopFirst());
    const stopSecond = subscribeToNotificationsChange(second);

    // WHEN the notifications change
    notifyNotificationsChanged();

    // THEN the second one is told all the same
    expect(second).toHaveBeenCalledTimes(1);
    stopSecond();
  });

  it("a listener that throws does not stop the others, nor the one that told them", () => {
    // GIVEN a screen that throws when it is told, and one that follows it
    const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
    const second = vi.fn();
    const stopFirst = subscribeToNotificationsChange(() => {
      throw new Error("boom");
    });
    const stopSecond = subscribeToNotificationsChange(second);

    // WHEN the notifications change
    // THEN nothing is thrown at the caller, the second one is told all the same, and the failure is logged
    expect(() => notifyNotificationsChanged()).not.toThrow();
    expect(second).toHaveBeenCalledTimes(1);
    expect(warn).toHaveBeenCalledTimes(1);
    stopFirst();
    stopSecond();
    warn.mockRestore();
  });
});
