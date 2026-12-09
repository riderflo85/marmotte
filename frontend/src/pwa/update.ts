import { useSyncExternalStore } from "react";
import { registerSW } from "virtual:pwa-register";

/** The shape of `registerSW`, which a test replaces with a fake. */
type RegisterServiceWorker = typeof registerSW;

/** Whether a new version of the app is installed and waits for the page to be reloaded. */
let waiting = false;

/** What `registerSW` gave back: it activates the waiting worker and reloads the page. `undefined` before registering. */
let updateServiceWorker: ((reloadPage?: boolean) => Promise<void>) | undefined;

/** The parties to tell when `waiting` changes: the components that read it. */
const listeners = new Set<() => void>();

/**
 * Registers the service worker of the app (`src/sw.ts`), once, when the app starts.
 *
 * The plugin registers it with the `prompt` strategy: a new version installs in the background and then waits, the
 * running page keeps the old one. `onNeedRefresh` is the plugin telling so; the flag is set and `appUpdate` tells those
 * who read it. The app never reloads by itself: it applies the update at the next opening (see `appUpdate.apply`).
 *
 * In development the service worker is off (`devOptions.enabled` is `false`): the registration then does nothing.
 *
 * https://vite-pwa-org.netlify.app/guide/prompt-for-update.html
 * https://developer.mozilla.org/en-US/docs/Web/API/ServiceWorkerContainer/register
 */
export function registerAppServiceWorker(register: RegisterServiceWorker = registerSW): void {
  updateServiceWorker = register({
    onNeedRefresh() {
      waiting = true;
      for (const listener of [...listeners]) {
        listener();
      }
    },
  });
}

/** The new version of the app that waits: whether there is one, how to apply it, and how to follow it. */
export const appUpdate = {
  /** Whether a new version is installed and waiting. */
  isWaiting(): boolean {
    return waiting;
  },

  /**
   * Applies the waiting version: the plugin tells the new worker to skip waiting (`{ type: "SKIP_WAITING" }`, which
   * `sw.ts` answers with `skipWaiting()`), then reloads the page once the new worker controls it. Nothing happens
   * when the service worker was never registered.
   *
   * https://developer.mozilla.org/en-US/docs/Web/API/ServiceWorkerGlobalScope/skipWaiting
   */
  async apply(): Promise<void> {
    await updateServiceWorker?.(true);
  },

  /** Calls `listener` each time the service worker reports a waiting version; returns the function that stops it. */
  subscribe(listener: () => void): () => void {
    listeners.add(listener);
    return () => {
      listeners.delete(listener);
    };
  },
};

/**
 * Whether a new version of the app waits, for a component: it renders again when that changes.
 *
 * https://react.dev/reference/react/useSyncExternalStore
 */
export function useAppUpdateWaiting(): boolean {
  return useSyncExternalStore(appUpdate.subscribe, appUpdate.isWaiting);
}
