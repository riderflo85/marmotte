import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

type InstallModule = typeof import("./install.ts");

/** The event that Chrome fires when the app can be installed: `prompt()` asks the parent, `userChoice` says what came. */
function installEvent(outcome: "accepted" | "dismissed" = "accepted") {
  const prompt = vi.fn<() => Promise<void>>().mockResolvedValue();
  const event = Object.assign(new Event("beforeinstallprompt", { cancelable: true }), {
    prompt,
    userChoice: Promise.resolve({ outcome, platform: "web" }),
  });
  return { event, prompt };
}

describe("the install prompt", () => {
  let install: InstallModule;
  let target: EventTarget;

  beforeEach(async () => {
    // The module keeps the event it captured: each test starts with a new copy of it.
    vi.resetModules();
    install = await import("./install.ts");
    target = new EventTarget();
    install.captureInstallPrompt(target);
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("cannot prompt before the browser offers the installation", () => {
    // GIVEN a page where the browser has not fired `beforeinstallprompt`
    // WHEN the prompt is asked for
    // THEN there is none
    expect(install.canPromptInstall()).toBe(false);
  });

  it("keeps the offer of the browser, and holds back its own banner", () => {
    // GIVEN an offer of the browser
    const { event } = installEvent();

    // WHEN it comes
    target.dispatchEvent(event);

    // THEN the page can prompt, and the browser's own banner is held back
    expect(install.canPromptInstall()).toBe(true);
    expect(event.defaultPrevented).toBe(true);
  });

  it("prompts the parent, and says whether the app was installed", async () => {
    // GIVEN an offer of the browser
    const { event, prompt } = installEvent("accepted");
    target.dispatchEvent(event);

    // WHEN the parent is prompted
    const installed = await install.promptInstall();

    // THEN the browser asked, and the parent said yes
    expect(prompt).toHaveBeenCalledTimes(1);
    expect(installed).toBe(true);
  });

  it("says no when the parent dismisses the prompt, and the offer is used up", async () => {
    // GIVEN an offer of the browser
    const { event, prompt } = installEvent("dismissed");
    target.dispatchEvent(event);

    // WHEN the parent dismisses it, then the prompt is asked for again
    const first = await install.promptInstall();
    const second = await install.promptInstall();

    // THEN the first said no, and the offer cannot be used twice
    expect(first).toBe(false);
    expect(second).toBe(false);
    expect(prompt).toHaveBeenCalledTimes(1);
    expect(install.canPromptInstall()).toBe(false);
  });

  it("says no when the browser refuses to prompt", async () => {
    // GIVEN an offer whose prompt fails
    const { event, prompt } = installEvent();
    prompt.mockRejectedValue(new DOMException("already used", "InvalidStateError"));
    const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
    target.dispatchEvent(event);

    // WHEN the parent is prompted
    // THEN nothing is thrown
    await expect(install.promptInstall()).resolves.toBe(false);
    expect(warn).toHaveBeenCalledTimes(1);
  });

  it("forgets the offer when the app is installed", () => {
    // GIVEN an offer of the browser
    target.dispatchEvent(installEvent().event);

    // WHEN the app gets installed (from the menu of the browser, for instance)
    target.dispatchEvent(new Event("appinstalled"));

    // THEN there is nothing to prompt
    expect(install.canPromptInstall()).toBe(false);
  });

  it("ignores an event that is not an offer", () => {
    // GIVEN an event with the right name and no `prompt()`
    target.dispatchEvent(new Event("beforeinstallprompt", { cancelable: true }));

    // THEN there is nothing to prompt
    expect(install.canPromptInstall()).toBe(false);
  });

  it("tells those who listen when the offer comes and when it goes", async () => {
    // GIVEN a listener
    const listener = vi.fn();
    const stop = install.subscribeToInstallPrompt(listener);

    // WHEN the offer comes, then is used
    target.dispatchEvent(installEvent().event);
    expect(listener).toHaveBeenCalledTimes(1);
    await install.promptInstall();
    expect(listener).toHaveBeenCalledTimes(2);

    // THEN, once stopped, the listener hears nothing more
    stop();
    target.dispatchEvent(installEvent().event);
    expect(listener).toHaveBeenCalledTimes(2);
  });
});
