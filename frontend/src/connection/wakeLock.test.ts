import { afterEach, describe, expect, it, onTestFinished, vi, type Mock } from "vitest";

import { fakePage } from "../test/fakePage.ts";
import { ScreenWakeLock } from "./wakeLock.ts";

/** A lock the way the browser gives it: it can be released by the page or by the browser (when the page is hidden). */
class FakeSentinel {
  released = false;
  readonly #listeners = new Set<() => void>();

  addEventListener(type: "release", listener: () => void): void {
    if (type === "release") {
      this.#listeners.add(listener);
    }
  }

  async release(): Promise<void> {
    this.#letGo();
  }

  /** What the browser does when the page is hidden: the lock is gone, and `release` is announced. */
  releasedByBrowser(): void {
    this.#letGo();
  }

  /** The lock is gone, and the event never arrives (a browser that does not announce it). */
  releasedWithoutEvent(): void {
    this.released = true;
  }

  #letGo(): void {
    if (this.released) {
      return;
    }
    this.released = true;
    for (const listener of [...this.#listeners]) {
      listener();
    }
  }
}

/** A navigator with the Screen Wake Lock API, which keeps every lock it gave. */
function fakeNavigator(): {
  nav: ConstructorParameters<typeof ScreenWakeLock>[0];
  sentinels: FakeSentinel[];
  request: Mock<(type: "screen") => Promise<FakeSentinel>>;
} {
  const sentinels: FakeSentinel[] = [];
  const request = vi.fn<(type: "screen") => Promise<FakeSentinel>>(async () => {
    const sentinel = new FakeSentinel();
    sentinels.push(sentinel);
    return sentinel;
  });
  return { nav: { wakeLock: { request } }, sentinels, request };
}

describe("ScreenWakeLock", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("asks for the lock when wanted and releases it", async () => {
    // GIVEN a page that is visible and a browser with the API
    const page = fakePage();
    const { nav, sentinels, request } = fakeNavigator();
    const lock = new ScreenWakeLock(nav, page.doc);

    // WHEN the screen is wanted on
    await lock.want(true);

    // THEN a screen lock was asked for, once, and it is held
    expect(request).toHaveBeenCalledTimes(1);
    expect(request).toHaveBeenCalledWith("screen");
    expect(sentinels[0]!.released).toBe(false);

    // WHEN it is wanted on again
    await lock.want(true);

    // THEN nothing more is asked
    expect(request).toHaveBeenCalledTimes(1);

    // WHEN it is no longer wanted
    await lock.want(false);

    // THEN the lock is released
    expect(sentinels[0]!.released).toBe(true);
  });

  it("asks again when the page comes back visible", async () => {
    // GIVEN a lock that is held
    const page = fakePage();
    const { nav, sentinels, request } = fakeNavigator();
    const lock = new ScreenWakeLock(nav, page.doc);
    await lock.want(true);

    // WHEN the page is hidden: the browser lets the lock go by itself
    page.hide();
    sentinels[0]!.releasedByBrowser();

    // THEN nothing is asked while the page is hidden (the browser would refuse)
    expect(request).toHaveBeenCalledTimes(1);

    // WHEN the page comes back to the front
    page.show();
    await vi.waitFor(() => expect(request).toHaveBeenCalledTimes(2));

    // THEN a new lock is held
    expect(sentinels[1]!.released).toBe(false);

    // WHEN the screen is no longer wanted, and the page is hidden and shown again
    await lock.want(false);
    page.hide();
    page.show();

    // THEN nothing is asked again, and the last lock is released
    expect(request).toHaveBeenCalledTimes(2);
    expect(sentinels[1]!.released).toBe(true);
  });

  it("asks again when the browser let the lock go without announcing it", async () => {
    // GIVEN a lock that is held
    const page = fakePage();
    const { nav, sentinels, request } = fakeNavigator();
    const lock = new ScreenWakeLock(nav, page.doc);
    await lock.want(true);

    // WHEN the lock is gone but its `release` event never came, and the page comes back to the front
    sentinels[0]!.releasedWithoutEvent();
    page.hide();
    page.show();

    // THEN a new lock is asked for
    await vi.waitFor(() => expect(request).toHaveBeenCalledTimes(2));
  });

  it("stops listening to the page when it is no longer wanted", async () => {
    // GIVEN a lock that is held
    const page = fakePage();
    const { nav } = fakeNavigator();
    const removeListener = vi.spyOn(page.doc, "removeEventListener");
    const lock = new ScreenWakeLock(nav, page.doc);
    await lock.want(true);

    // WHEN it is no longer wanted
    await lock.want(false);

    // THEN the page is no longer listened to
    expect(removeListener).toHaveBeenCalledWith("visibilitychange", expect.any(Function));
  });

  it("waits for the page to be visible when it is hidden at the time", async () => {
    // GIVEN a hidden page
    const page = fakePage();
    page.hide();
    const { nav, request } = fakeNavigator();
    const lock = new ScreenWakeLock(nav, page.doc);

    // WHEN the screen is wanted on
    await lock.want(true);

    // THEN nothing is asked yet
    expect(request).not.toHaveBeenCalled();

    // WHEN the page comes back to the front
    page.show();

    // THEN the lock is asked for
    await vi.waitFor(() => expect(request).toHaveBeenCalledTimes(1));
  });

  it("releases a lock that arrives after it was no longer wanted", async () => {
    // GIVEN a browser whose answer is slow
    const page = fakePage();
    const sentinel = new FakeSentinel();
    let grant: (granted: FakeSentinel) => void = () => {};
    const nav = {
      wakeLock: {
        request: vi.fn<(type: "screen") => Promise<FakeSentinel>>(
          () =>
            new Promise<FakeSentinel>((resolve) => {
              grant = resolve;
            }),
        ),
      },
    };
    const lock = new ScreenWakeLock(nav, page.doc);

    // WHEN the lock is asked for and given up before the answer
    const wanting = lock.want(true);
    const unwanting = lock.want(false);
    grant(sentinel);
    await Promise.all([wanting, unwanting]);

    // THEN the lock that arrives is released at once, and no second one was asked for
    expect(sentinel.released).toBe(true);
    expect(nav.wakeLock.request).toHaveBeenCalledTimes(1);
  });

  it("keeps the lock that arrives when the screen is wanted again before the answer", async () => {
    // GIVEN a browser whose answer is slow
    vi.useFakeTimers();
    onTestFinished(() => {
      vi.useRealTimers();
    });
    const page = fakePage();
    const sentinel = new FakeSentinel();
    let grant: (granted: FakeSentinel) => void = () => {};
    const request = vi.fn<(type: "screen") => Promise<FakeSentinel>>(
      () =>
        new Promise<FakeSentinel>((resolve) => {
          grant = resolve;
        }),
    );
    const lock = new ScreenWakeLock({ wakeLock: { request } }, page.doc);

    // WHEN the screen is wanted, given up and wanted again before the answer
    void lock.want(true);
    void lock.want(false);
    let wantedAgain = false;
    void lock.want(true).then(() => {
      wantedAgain = true;
    });
    await vi.advanceTimersByTimeAsync(0);

    // THEN the last ask waits for the lock
    expect(wantedAgain).toBe(false);

    // WHEN the lock arrives
    grant(sentinel);
    await vi.advanceTimersByTimeAsync(0);

    // THEN the last ask is done, the lock is kept, and only one was asked for
    expect(wantedAgain).toBe(true);
    expect(sentinel.released).toBe(false);
    expect(request).toHaveBeenCalledTimes(1);
  });

  it("does not ask twice while the first answer is awaited", async () => {
    // GIVEN a browser whose answer is slow
    const page = fakePage();
    let grant: (granted: FakeSentinel) => void = () => {};
    const nav = {
      wakeLock: {
        request: vi.fn<(type: "screen") => Promise<FakeSentinel>>(
          () =>
            new Promise<FakeSentinel>((resolve) => {
              grant = resolve;
            }),
        ),
      },
    };
    const lock = new ScreenWakeLock(nav, page.doc);

    // WHEN the screen is wanted twice, and the page changes, before the answer
    const first = lock.want(true);
    const second = lock.want(true);
    page.hide();
    page.show();
    grant(new FakeSentinel());
    await Promise.all([first, second]);

    // THEN one lock was asked for
    expect(nav.wakeLock.request).toHaveBeenCalledTimes(1);
  });

  it("keeps going when the browser refuses the lock", async () => {
    // GIVEN a browser that refuses (low battery, for instance)
    const page = fakePage();
    vi.spyOn(console, "warn").mockImplementation(() => {});
    const request = vi.fn<(type: "screen") => Promise<FakeSentinel>>(async () => {
      throw new DOMException("refused", "NotAllowedError");
    });
    const lock = new ScreenWakeLock({ wakeLock: { request } }, page.doc);

    // WHEN the screen is wanted on
    // THEN nothing throws
    await expect(lock.want(true)).resolves.toBeUndefined();

    // WHEN the page comes back to the front, the lock is asked for again
    page.hide();
    page.show();
    await vi.waitFor(() => expect(request).toHaveBeenCalledTimes(2));
  });

  it("does not let a failure to release escape", async () => {
    // GIVEN a lock that cannot be released, and a browser that gives it
    const page = fakePage();
    const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
    const sentinel = new FakeSentinel();
    sentinel.release = async () => {
      throw new DOMException("gone", "InvalidStateError");
    };
    const lock = new ScreenWakeLock({ wakeLock: { request: async () => sentinel } }, page.doc);
    await lock.want(true);

    // WHEN the screen is no longer wanted
    // THEN nothing throws (the hook does not await it: a rejection would be unhandled), and the failure is logged
    await expect(lock.want(false)).resolves.toBeUndefined();
    expect(warn).toHaveBeenCalledWith("The screen lock could not be released.", expect.any(DOMException));
  });

  it("does not let a failure to release escape when the lock arrives late", async () => {
    // GIVEN a browser whose answer is slow, and a lock that cannot be released
    const page = fakePage();
    const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
    const sentinel = new FakeSentinel();
    sentinel.release = async () => {
      throw new DOMException("gone", "InvalidStateError");
    };
    let grant: (granted: FakeSentinel) => void = () => {};
    const request = vi.fn<(type: "screen") => Promise<FakeSentinel>>(
      () =>
        new Promise<FakeSentinel>((resolve) => {
          grant = resolve;
        }),
    );
    const lock = new ScreenWakeLock({ wakeLock: { request } }, page.doc);

    // WHEN the screen is given up before the answer, and the lock arrives
    const wanting = lock.want(true);
    await lock.want(false);
    grant(sentinel);

    // THEN nothing throws, and the failure is logged
    await expect(wanting).resolves.toBeUndefined();
    expect(warn).toHaveBeenCalledWith("The screen lock could not be released.", expect.any(DOMException));
  });

  it("does nothing without the API", async () => {
    // GIVEN a browser without the Screen Wake Lock API
    const page = fakePage();
    const addListener = vi.spyOn(page.doc, "addEventListener");
    const lock = new ScreenWakeLock({}, page.doc);

    // WHEN the screen is wanted on, then off
    // THEN nothing happens, nothing throws, and no listener is added
    await expect(lock.want(true)).resolves.toBeUndefined();
    await expect(lock.want(false)).resolves.toBeUndefined();
    expect(addListener).not.toHaveBeenCalled();
  });
});
