import { useSyncExternalStore } from "react";

import { canPromptInstall, subscribeToInstallPrompt } from "../device/install.ts";

/** Whether the browser offers to install the app now (`beforeinstallprompt` was fired and not used), and follows it. */
export function useCanPromptInstall(): boolean {
  // https://react.dev/reference/react/useSyncExternalStore
  return useSyncExternalStore(subscribeToInstallPrompt, canPromptInstall);
}
