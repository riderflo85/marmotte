import { renderHook, act } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

type UpdateModule = typeof import("./update.ts");
type RegisterOptions = { onNeedRefresh?: () => void };

/** A fresh copy of the module: the flag of a waiting version lives in it, and must not leak from one test to the next. */
async function loadUpdate(): Promise<UpdateModule> {
  vi.resetModules();
  return import("./update.ts");
}

/** A `registerSW` that keeps its options, and returns the function that applies the new version. */
function fakeRegister() {
  const updateSW = vi.fn<(reloadPage?: boolean) => Promise<void>>(() => Promise.resolve());
  let options: RegisterOptions = {};
  const register = vi.fn((given?: RegisterOptions) => {
    options = given ?? {};
    return updateSW;
  });
  return { register, updateSW, needRefresh: () => options.onNeedRefresh?.() };
}

describe("appUpdate", () => {
  beforeEach(() => {
    vi.resetModules();
  });

  it("is not waiting until the service worker says so", async () => {
    // GIVEN the service worker is registered
    const { registerAppServiceWorker, appUpdate } = await loadUpdate();
    const fake = fakeRegister();
    const listener = vi.fn();
    appUpdate.subscribe(listener);
    registerAppServiceWorker(fake.register);

    // THEN no new version is waiting yet
    expect(appUpdate.isWaiting()).toBe(false);

    // WHEN the service worker reports a new version
    fake.needRefresh();

    // THEN it is waiting, and the listener was told
    expect(appUpdate.isWaiting()).toBe(true);
    expect(listener).toHaveBeenCalledTimes(1);
  });

  it("stops telling a listener that unsubscribed", async () => {
    // GIVEN a listener that unsubscribed
    const { registerAppServiceWorker, appUpdate } = await loadUpdate();
    const fake = fakeRegister();
    const listener = vi.fn();
    appUpdate.subscribe(listener)();
    registerAppServiceWorker(fake.register);

    // WHEN a new version is reported
    fake.needRefresh();

    // THEN it was not told
    expect(listener).not.toHaveBeenCalled();
  });

  it("apply reloads with the new service worker", async () => {
    // GIVEN a new version is waiting
    const { registerAppServiceWorker, appUpdate } = await loadUpdate();
    const fake = fakeRegister();
    registerAppServiceWorker(fake.register);
    fake.needRefresh();

    // WHEN it is applied
    await appUpdate.apply();

    // THEN the function of the registration is called with `true`: it activates the new worker and reloads the page
    expect(fake.updateSW).toHaveBeenCalledExactlyOnceWith(true);
  });

  it("apply does nothing when no service worker was registered", async () => {
    // GIVEN the service worker was never registered (the development server)
    const { appUpdate } = await loadUpdate();

    // WHEN a new version is applied
    // THEN nothing happens, and nothing fails
    await expect(appUpdate.apply()).resolves.toBeUndefined();
  });
});

describe("useAppUpdateWaiting", () => {
  it("follows the flag of a waiting version", async () => {
    // GIVEN a component that reads the hook, and a service worker that is registered
    const { registerAppServiceWorker, useAppUpdateWaiting } = await loadUpdate();
    const fake = fakeRegister();
    registerAppServiceWorker(fake.register);
    const { result } = renderHook(() => useAppUpdateWaiting());
    expect(result.current).toBe(false);

    // WHEN a new version is reported
    act(() => fake.needRefresh());

    // THEN the hook says it is waiting
    expect(result.current).toBe(true);
  });
});
