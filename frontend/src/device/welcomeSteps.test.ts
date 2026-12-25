import { describe, expect, it } from "vitest";

import { firstWelcomeStep, welcomeSteps, type WelcomeStep } from "./welcomeSteps.ts";

describe("welcomeSteps", () => {
  it("skips the installation when the app is installed", () => {
    // GIVEN an installed app, then an app in a tab of the browser
    // THEN the first has no installation step, and the order of the others never changes
    expect(welcomeSteps(true)).toEqual(["pairing", "notifications"]);
    expect(welcomeSteps(false)).toEqual(["install", "pairing", "notifications"]);
  });
});

describe("firstWelcomeStep", () => {
  it.each<{ installed: boolean; paired: boolean; step: WelcomeStep }>([
    // The first launch of an app in a tab: it starts with the installation.
    { installed: false, paired: false, step: "install" },
    // The first launch of an installed app: the installation is skipped.
    { installed: true, paired: false, step: "pairing" },
    // A reload once paired (iOS opens the address of a notification itself): back at the notifications, installed or not.
    { installed: false, paired: true, step: "notifications" },
    { installed: true, paired: true, step: "notifications" },
  ])("installed $installed, paired $paired: starts at $step", ({ installed, paired, step }) => {
    // GIVEN what the device is
    // WHEN the first launch looks for where to start
    // THEN it resumes where the parent was, with a step that the flow has
    expect(firstWelcomeStep({ installed, paired })).toBe(step);
    expect(welcomeSteps(installed)).toContain(step);
  });
});
