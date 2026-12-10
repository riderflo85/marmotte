import { useSyncExternalStore } from "react";

import { getPhoneId } from "../device/identity.ts";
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

/**
 * The identifier of this device at the babyphone (`getPhoneId`), or `null` while it has none: read again when the
 * notifications are switched on or sent again, which is when the babyphone gives it. `storage` is the one of the device
 * (`null` where the browser refuses it).
 *
 * https://react.dev/reference/react/useSyncExternalStore
 */
export function useDevicePhoneId(storage: Storage | null): number | null {
  return useSyncExternalStore(subscribeToNotificationsChange, () => (storage === null ? null : getPhoneId(storage)));
}
