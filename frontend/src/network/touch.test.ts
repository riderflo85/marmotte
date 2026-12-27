import { describe, expect, it, vi } from "vitest";

import { startTouchReports, TOUCH_EVERY_MS } from "./touch.ts";

/** Starts the reports on a target of its own, with a clock moved by hand. */
function start(send = vi.fn(() => Promise.resolve<unknown>(undefined))) {
  const target = new EventTarget();
  const clock = { ms: 0 };
  const stop = startTouchReports(send, { target, now: () => clock.ms });
  const gesture = (type: string) => target.dispatchEvent(new Event(type));
  return { send, clock, stop, gesture };
}

describe("startTouchReports", () => {
  it.each(["pointerdown", "keydown"])("reports a %s", (type) => {
    const { send, gesture } = start();
    gesture(type);
    expect(send).toHaveBeenCalledTimes(1);
  });

  it("says nothing without a gesture: a page that only opened was not touched", () => {
    const { send, gesture } = start();
    for (const type of ["focus", "visibilitychange", "scroll", "pointermove"]) {
      gesture(type);
    }
    expect(send).not.toHaveBeenCalled();
  });

  it("reports once per period at most", () => {
    const { send, clock, gesture } = start();
    gesture("pointerdown");
    clock.ms = TOUCH_EVERY_MS - 1;
    gesture("keydown");
    expect(send).toHaveBeenCalledTimes(1);
    clock.ms = TOUCH_EVERY_MS;
    gesture("keydown");
    expect(send).toHaveBeenCalledTimes(2);
  });

  it("stays silent when a report fails", async () => {
    const { send, gesture } = start(vi.fn(() => Promise.reject(new TypeError("cut"))));
    gesture("pointerdown");
    // An unhandled rejection would fail the run.
    await Promise.resolve();
    expect(send).toHaveBeenCalledTimes(1);
  });

  it("stops listening when asked", () => {
    const { send, stop, gesture } = start();
    stop();
    gesture("pointerdown");
    gesture("keydown");
    expect(send).not.toHaveBeenCalled();
  });
});
