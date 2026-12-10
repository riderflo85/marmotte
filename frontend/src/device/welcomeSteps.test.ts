import { describe, expect, it } from "vitest";

import { firstWelcomeStep, welcomeSteps, type WelcomeStep } from "./welcomeSteps.ts";

describe("welcomeSteps", () => {
  it("skips the installation when the app is installed", () => {
    // GIVEN an installed app, then an app in a tab of the browser
    // THEN the first has no installation step, and the order of the others never changes
    expect(welcomeSteps(true)).toEqual(["name", "notifications"]);
    expect(welcomeSteps(false)).toEqual(["install", "name", "notifications"]);
  });
});

describe("firstWelcomeStep", () => {
  it.each<{ installed: boolean; nameStored: boolean; step: WelcomeStep }>([
    // The first launch of an app in a tab: it starts with the installation.
    { installed: false, nameStored: false, step: "install" },
    // The first launch of an installed app: the installation is skipped.
    { installed: true, nameStored: false, step: "name" },
    // A reload after the name was confirmed (iOS opens the address of a notification itself): the parent is back at the
    // notifications, installed or not.
    { installed: false, nameStored: true, step: "notifications" },
    { installed: true, nameStored: true, step: "notifications" },
  ])("installed $installed, name stored $nameStored: starts at $step", ({ installed, nameStored, step }) => {
    // GIVEN what the device is and what it kept
    // WHEN the first launch looks for where to start
    // THEN it resumes where the parent was
    expect(firstWelcomeStep({ installed, nameStored })).toBe(step);
  });

  it("always starts at a step that the flow has", () => {
    // GIVEN every combination
    for (const installed of [true, false]) {
      for (const nameStored of [true, false]) {
        // THEN the first step is one of the steps of the flow, so that it has an index
        expect(welcomeSteps(installed)).toContain(firstWelcomeStep({ installed, nameStored }));
      }
    }
  });
});
