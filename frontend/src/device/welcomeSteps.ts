/*
 * The steps of the first launch, and where it starts. A page that reloads in the middle of the first launch (iOS opens the
 * address of a notification itself, even the test one of the last step) must not send the parent back to the first step:
 * the pairing of the device tells how far the parent got.
 */

/** The steps of the first launch: the installation, the pairing of the device, the notifications. */
export type WelcomeStep = "install" | "pairing" | "notifications";

/** The steps of the first launch, in order: the installation is skipped when the app is installed. */
export function welcomeSteps(installed: boolean): WelcomeStep[] {
  return installed ? ["pairing", "notifications"] : ["install", "pairing", "notifications"];
}

/**
 * The step of the first launch. A paired device is at the notifications, the last step, which only it can reach; otherwise
 * the parent is at the first step of `welcomeSteps` (`installed` also covers an installation passed over).
 */
export function firstWelcomeStep({ installed, paired }: { installed: boolean; paired: boolean }): WelcomeStep {
  return paired ? "notifications" : welcomeSteps(installed)[0];
}
