/*
 * The steps of the first launch, and where it starts. A page that reloads in the middle of the first launch (iOS opens the
 * address of a notification itself, even the test one of the last step) must not send the parent back to the first step:
 * what the device kept tells how far the parent got.
 */

/** The steps of the first launch: the installation, the name of the device, the notifications. */
export type WelcomeStep = "install" | "name" | "notifications";

/** The steps of the first launch, in order: the installation is skipped when the app is installed. */
export function welcomeSteps(installed: boolean): WelcomeStep[] {
  return installed ? ["name", "notifications"] : ["install", "name", "notifications"];
}

/**
 * The step where the first launch starts. A device that kept a name (the parent confirmed the name step, then the page
 * reloaded) resumes at the notifications; otherwise it starts at the first step of `welcomeSteps`.
 */
export function firstWelcomeStep({ installed, nameStored }: { installed: boolean; nameStored: boolean }): WelcomeStep {
  if (nameStored) {
    return "notifications";
  }
  return welcomeSteps(installed)[0];
}
