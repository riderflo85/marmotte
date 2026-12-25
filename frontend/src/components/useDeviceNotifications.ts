import { useSyncExternalStore } from "react";

import { notificationsEnabled, type PushEnv } from "../device/notifications.ts";
import { subscribeToNotificationsChange } from "../device/notificationsChange.ts";

/**
 * Whether the notifications are on for this device (`notificationsEnabled`), read again when they are switched on or sent
 * again (`notifyNotificationsChanged`): a screen that shows it never keeps what is no longer true.
 *
 * https://react.dev/reference/react/useSyncExternalStore
 */
export function useNotificationsEnabled(env: PushEnv): boolean {
  return useSyncExternalStore(subscribeToNotificationsChange, () => notificationsEnabled(env));
}
