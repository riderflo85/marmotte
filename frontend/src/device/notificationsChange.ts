/*
 * What tells the screens that the notifications of this device changed: the identifier the babyphone gave it (set when
 * the notifications are switched on, and again when the subscription is sent again). The permission and the identifier
 * live in the browser and in the storage, which tell nobody when they change; a screen that reads them (the reminder, the
 * list of the phones) reads them again when it is told here, so that it never shows what is no longer true.
 */

/** The parties to tell: the screens that read whether the notifications are on, or the identifier of this device. */
const listeners = new Set<() => void>();

/**
 * Tells every screen that follows the notifications that they changed: call it once the change is kept. Never throws: a
 * screen that fails when it is told is logged for the developer, and the others are told all the same (the change
 * itself, a device that is registered, is not undone by a screen).
 */
export function notifyNotificationsChanged(): void {
  // A copy: a listener may stop following while it is told.
  for (const listener of [...listeners]) {
    try {
      listener();
    } catch (error) {
      console.warn("A screen failed when the notifications of this device changed.", error);
    }
  }
}

/** Calls `listener` each time the notifications change; gives the function that stops it (`useSyncExternalStore`). */
export function subscribeToNotificationsChange(listener: () => void): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}
